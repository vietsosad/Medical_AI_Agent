"""Versioned schema migrations (roadmap P1: replace boot-time ad-hoc ALTERs).

Before this module, every boot re-ran ``create_all`` plus a growing list of
``ALTER TABLE ... ADD COLUMN IF NOT EXISTS`` statements, with no record of
which schema a database was actually on. Now:

- ``schema_migrations`` records each applied version with its timestamp;
- migrations run once, in order, inside one transaction, serialised across
  workers on PostgreSQL by an advisory transaction lock;
- ``/health/ready`` compares the database against ``SCHEMA_HEAD`` and refuses
  traffic until they match;
- the same runner is a CLI for operators::

      python -m src.services.schema_migrations status
      python -m src.services.schema_migrations apply

Rules for adding a migration: append only, never edit an applied one, keep
each step idempotent (a half-migrated pre-versioning database must survive
it), and keep new columns nullable so an old row reads as "unknown".
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection

from src.models.db_models import SimpleAgentChatSession, SimpleAgentNurseReview, get_utc_now

MigrationStep = Callable[[AsyncConnection, str], Awaitable[None]]

# Arbitrary constant: one advisory lock id for "schema migration in progress".
_PG_ADVISORY_LOCK_ID = 7_310_052_026


@dataclass(frozen=True)
class Migration:
    version: str
    description: str
    step: MigrationStep


async def _existing_columns(conn: AsyncConnection, dialect: str, table: str) -> set[str]:
    if dialect == "postgresql":
        rows = await conn.execute(
            text("SELECT column_name FROM information_schema.columns WHERE table_name = :table"),
            {"table": table},
        )
        return {str(row[0]) for row in rows.fetchall()}
    rows = await conn.execute(text(f"PRAGMA table_info({table})"))
    return {str(row[1]) for row in rows.fetchall()}


async def add_columns(
    conn: AsyncConnection, dialect: str, table: str, columns: tuple[tuple[str, str], ...]
) -> None:
    """Idempotently add nullable columns to an existing table."""
    existing = await _existing_columns(conn, dialect, table)
    if not existing:
        return  # table absent on this backend (e.g. Postgres-only table on SQLite)
    for column, ddl_type in columns:
        if column not in existing:
            await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))


# -- migrations ---------------------------------------------------------------


async def _m0001_baseline_additive_columns(conn: AsyncConnection, dialect: str) -> None:
    """Every column the pre-versioning boot loop used to ALTER in."""
    from src.services.db import _ADDITIVE_COLUMNS_BY_TABLE

    for table, columns in _ADDITIVE_COLUMNS_BY_TABLE:
        await add_columns(conn, dialect, table, columns)


_PILOT_RELIABILITY_CHAT_SESSION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("start_submission_id", "VARCHAR(64)"),
    ("corpus_release_id", "VARCHAR"),
    ("corpus_checksum", "VARCHAR"),
    ("ai_proposed_esi", "INTEGER"),
)
_PILOT_RELIABILITY_REVIEW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("alert_acknowledged_at", "TIMESTAMP"),
    ("alert_acknowledged_by", "VARCHAR"),
)


async def _m0002_pilot_reliability(conn: AsyncConnection, dialect: str) -> None:
    """Idempotent opening, corpus provenance, SQL-side queue, alert acknowledgement."""
    await add_columns(conn, dialect, "simple_agent_chat_sessions", _PILOT_RELIABILITY_CHAT_SESSION_COLUMNS)
    await add_columns(conn, dialect, "simple_agent_nurse_reviews", _PILOT_RELIABILITY_REVIEW_COLUMNS)
    # NULLs are distinct in a unique index on both PostgreSQL and SQLite, so
    # every pre-existing row (NULL submission id) stays valid.
    await conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_simple_chat_sessions_patient_submission "
            "ON simple_agent_chat_sessions (patient_id, start_submission_id)"
        )
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_simple_agent_chat_sessions_ai_proposed_esi "
            "ON simple_agent_chat_sessions (ai_proposed_esi)"
        )
    )


def _min_level(value: Any) -> int | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    levels = [level for level in (value or []) if isinstance(level, int) and 1 <= level <= 5]
    return min(levels) if levels else None


async def _m0003_backfill_pilot_queue(conn: AsyncConnection, dialect: str) -> None:
    """Backfill ``ai_proposed_esi`` and create the review row of every reviewable case.

    After this, ``GET /nurse-simple/queue`` never needs to write: review rows
    are created when a case becomes reviewable, and legacy cases already have one.
    """
    sessions = SimpleAgentChatSession.__table__
    reviews = SimpleAgentNurseReview.__table__

    pending = await conn.execute(
        select(sessions.c.session_id, sessions.c.matched_esi_levels).where(
            sessions.c.status == "COMPLETED", sessions.c.ai_proposed_esi.is_(None)
        )
    )
    for session_id, levels in pending.fetchall():
        level = _min_level(levels)
        if level is not None:
            await conn.execute(
                update(sessions).where(sessions.c.session_id == session_id).values(ai_proposed_esi=level)
            )

    reviewable = await conn.execute(
        select(sessions.c.session_id)
        .outerjoin(reviews, reviews.c.session_id == sessions.c.session_id)
        .where(
            reviews.c.session_id.is_(None),
            (sessions.c.status == "COMPLETED")
            | ((sessions.c.status == "ACTIVE") & (sessions.c.attention_required.is_(True))),
        )
    )
    now = get_utc_now()
    for (session_id,) in reviewable.fetchall():
        await conn.execute(
            insert(reviews).values(
                session_id=session_id,
                review_status="WAITING_REVIEW",
                version=0,
                is_overridden=False,
                created_at=now,
                updated_at=now,
            )
        )


_RESOURCE_HYPOTHESIS_COLUMNS: tuple[tuple[str, str], ...] = (
    ("resource_count_hypothesis", "INTEGER"),
    ("resource_count_hypothesis_used", "BOOLEAN"),
)


async def _m0004_resource_count_hypothesis(conn: AsyncConnection, dialect: str) -> None:
    """Keep the model's resource estimate apart from the patient's facts (plan P0-04).

    Purely additive. An estimate an older row wrote into ``facts`` is left
    where it is: decisions and handoffs ignore clinician-only values found
    there, and no provenance is invented for it.
    """
    await add_columns(conn, dialect, "simple_agent_sessions", _RESOURCE_HYPOTHESIS_COLUMNS)


_ALERT_ID_CHAT_SESSION_COLUMNS: tuple[tuple[str, str], ...] = (("attention_alert_id", "VARCHAR(64)"),)
_ALERT_ID_REVIEW_COLUMNS: tuple[tuple[str, str], ...] = (("acknowledged_alert_id", "VARCHAR(64)"),)


async def _m0005_alert_ids(conn: AsyncConnection, dialect: str) -> None:
    """Give each emergency alert an id, and record which one an acknowledgement named (plan §4.2).

    Purely additive. A flag raised before this has no id; its acknowledgement
    is read by time (see ``simple_alert_lifecycle``), and no id is invented
    for it.
    """
    await add_columns(conn, dialect, "simple_agent_chat_sessions", _ALERT_ID_CHAT_SESSION_COLUMNS)
    await add_columns(conn, dialect, "simple_agent_nurse_reviews", _ALERT_ID_REVIEW_COLUMNS)


_DECISION_RECORDS = "simple_agent_decision_records"


async def _m0006_decision_records(conn: AsyncConnection, dialect: str) -> None:
    """Keep each case's verified conclusion, and refuse to rewrite it (plan P0-07).

    The table itself is created by ``create_all``. This step makes it
    append-only at the database, on both backends: an ``UPDATE`` is refused,
    so neither a bug nor a hand-run statement can change what a case
    concluded. Deleting a case's data stays possible. Cases concluded before
    this have no record; none is invented for them (plan T16).
    """
    message = "simple_agent_decision_records is append-only"
    if dialect == "postgresql":
        await conn.execute(
            text(
                "CREATE OR REPLACE FUNCTION simple_decision_records_refuse_update() RETURNS trigger "
                f"AS $$ BEGIN RAISE EXCEPTION '{message}'; END; $$ LANGUAGE plpgsql"
            )
        )
        await conn.execute(text(f"DROP TRIGGER IF EXISTS simple_decision_records_append_only ON {_DECISION_RECORDS}"))
        await conn.execute(
            text(
                f"CREATE TRIGGER simple_decision_records_append_only BEFORE UPDATE ON {_DECISION_RECORDS} "
                "FOR EACH ROW EXECUTE FUNCTION simple_decision_records_refuse_update()"
            )
        )
        return
    await conn.execute(
        text(
            "CREATE TRIGGER IF NOT EXISTS simple_decision_records_append_only "
            f"BEFORE UPDATE ON {_DECISION_RECORDS} BEGIN SELECT RAISE(ABORT, '{message}'); END"
        )
    )


async def _m0007_profile_review(conn: AsyncConnection, dialect: str) -> None:
    await add_columns(conn, dialect, "simple_agent_sessions", (("profile_review", "JSON"),))


async def _m0008_staff_resource_count(conn: AsyncConnection, dialect: str) -> None:
    """Room for the resource count staff enter; an older case reads as "none entered"."""
    await add_columns(conn, dialect, "simple_agent_sessions", (("staff_resource_count", "INTEGER"),))


MIGRATIONS: tuple[Migration, ...] = (
    Migration("0001", "baseline additive columns (pre-versioning boot ALTERs)", _m0001_baseline_additive_columns),
    Migration("0002", "pilot reliability: idempotency, corpus provenance, alert ack", _m0002_pilot_reliability),
    Migration("0003", "backfill pilot queue: ai_proposed_esi + review rows", _m0003_backfill_pilot_queue),
    Migration("0004", "resource count hypothesis kept apart from patient facts", _m0004_resource_count_hypothesis),
    Migration("0005", "an id per emergency alert, named by its acknowledgement", _m0005_alert_ids),
    Migration("0006", "append-only record of each verified conclusion", _m0006_decision_records),
    Migration("0007", "session-scoped review of the selected EHR revision", _m0007_profile_review),
    Migration("0008", "resource count entered by staff for a finished case", _m0008_staff_resource_count),
)
SCHEMA_HEAD: str = MIGRATIONS[-1].version


# -- runner -------------------------------------------------------------------


async def _ensure_ledger(conn: AsyncConnection) -> None:
    await conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version VARCHAR(32) PRIMARY KEY, "
            "description VARCHAR(255) NOT NULL, "
            "applied_at TIMESTAMP NOT NULL)"
        )
    )


async def applied_versions(conn: AsyncConnection) -> list[str]:
    """Versions recorded in the ledger; empty when the ledger does not exist."""
    try:
        rows = await conn.execute(text("SELECT version FROM schema_migrations ORDER BY version"))
    except Exception:
        return []
    return [str(row[0]) for row in rows.fetchall()]


async def apply_migrations(conn: AsyncConnection, dialect: str) -> list[str]:
    """Apply every pending migration in order; return the versions applied now.

    Must run inside the caller's transaction (``engine.begin()``), after
    ``create_all`` so brand-new tables exist.
    """
    if dialect == "postgresql":
        await conn.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": _PG_ADVISORY_LOCK_ID})
    await _ensure_ledger(conn)
    done = set(await applied_versions(conn))
    applied_now: list[str] = []
    for migration in MIGRATIONS:
        if migration.version in done:
            continue
        await migration.step(conn, dialect)
        await conn.execute(
            text("INSERT INTO schema_migrations (version, description, applied_at) VALUES (:v, :d, :t)"),
            {"v": migration.version, "d": migration.description, "t": get_utc_now()},
        )
        applied_now.append(migration.version)
    return applied_now


def pending_versions(applied: list[str]) -> list[str]:
    done = set(applied)
    return [migration.version for migration in MIGRATIONS if migration.version not in done]


async def _cli(command: str) -> int:
    from src.services.db import async_engine, dialect_name, init_db_schema

    if command == "apply":
        await init_db_schema()
    async with async_engine.connect() as conn:
        applied = await applied_versions(conn)
    pending = pending_versions(applied)
    print(json.dumps({"dialect": dialect_name(), "head": SCHEMA_HEAD, "applied": applied, "pending": pending}, indent=2))
    await async_engine.dispose()
    return 0 if not pending else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MedTriage schema migrations")
    parser.add_argument("command", choices=["status", "apply"])
    args = parser.parse_args(argv)
    return asyncio.run(_cli(args.command))


if __name__ == "__main__":
    sys.exit(main())
