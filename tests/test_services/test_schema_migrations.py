"""Versioned schema migrations and the readiness probe (roadmap P1)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

import src.api.routes_ops as routes_ops
from src.main import app
from src.models.db_models import SimpleAgentChatSession, SimpleAgentNurseReview, User
from src.services.db import POSTGRES_ONLY_TABLES
from src.services.schema_migrations import (
    MIGRATIONS,
    SCHEMA_HEAD,
    add_columns,
    applied_versions,
    apply_migrations,
)
from src.simple_agent.fingerprint import FINGERPRINT_KEYS
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'migrations.db'}")
    yield engine
    await engine.dispose()


async def _create_tables(engine: AsyncEngine) -> None:
    tables = [table for table in SQLModel.metadata.sorted_tables if table.name not in POSTGRES_ONLY_TABLES]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: SQLModel.metadata.create_all(sync_conn, tables=tables))


@pytest.mark.asyncio
async def test_migrations_apply_once_and_record_the_head(engine) -> None:
    await _create_tables(engine)
    async with engine.begin() as conn:
        first = await apply_migrations(conn, "sqlite")
    async with engine.begin() as conn:
        second = await apply_migrations(conn, "sqlite")
        recorded = await applied_versions(conn)

    assert first == [migration.version for migration in MIGRATIONS]
    assert second == []
    assert recorded[-1] == SCHEMA_HEAD


@pytest.mark.asyncio
async def test_adding_columns_is_idempotent_on_a_pre_versioning_table(engine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE TABLE legacy_table (id VARCHAR PRIMARY KEY)"))
        for _ in range(2):
            await add_columns(conn, "sqlite", "legacy_table", (("note", "VARCHAR"), ("seen_at", "TIMESTAMP")))
        columns = {row[1] for row in (await conn.execute(text("PRAGMA table_info(legacy_table)"))).fetchall()}

    assert columns == {"id", "note", "seen_at"}


@pytest.mark.asyncio
async def test_the_backfill_prepares_legacy_cases_for_a_read_only_queue(engine) -> None:
    await _create_tables(engine)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        session.add(User(id="p-1", email="p@test.local", full_name="P", role="PATIENT"))
        session.add_all(
            [
                SimpleAgentChatSession(session_id="done", patient_id="p-1", status="COMPLETED", matched_esi_levels=[3, 2]),
                SimpleAgentChatSession(session_id="flagged", patient_id="p-1", status="ACTIVE", attention_required=True),
                SimpleAgentChatSession(session_id="talking", patient_id="p-1", status="ACTIVE"),
            ]
        )
        await session.commit()

    async with engine.begin() as conn:
        await apply_migrations(conn, "sqlite")

    async with maker() as session:
        reviews = {row.session_id for row in (await session.exec(select(SimpleAgentNurseReview))).all()}
        done = (await session.exec(select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == "done"))).one()
    assert reviews == {"done", "flagged"}
    assert done.ai_proposed_esi == 2


@pytest.mark.asyncio
async def test_the_resource_hypothesis_columns_reach_a_table_created_before_them(engine) -> None:
    # A database from before 0004: the engine-state table without the columns,
    # holding a legacy row whose estimate sits in ``facts``.
    async with engine.begin() as conn:
        await conn.execute(
            text("CREATE TABLE simple_agent_sessions (id VARCHAR PRIMARY KEY, session_id VARCHAR, facts JSON)")
        )
        await conn.execute(
            text(
                "INSERT INTO simple_agent_sessions (id, session_id, facts) "
                "VALUES ('r-1', 's-1', '{\"fact_target:resource_count\": 1}')"
            )
        )
        await _m0004(conn)
        await _m0004(conn)  # idempotent
        columns = {row[1] for row in (await conn.execute(text("PRAGMA table_info(simple_agent_sessions)"))).fetchall()}
        row = (await conn.execute(text("SELECT facts, resource_count_hypothesis FROM simple_agent_sessions"))).one()

    assert {"resource_count_hypothesis", "resource_count_hypothesis_used"} <= columns
    # Additive only: the legacy value is neither moved nor given a provenance.
    assert row == ('{"fact_target:resource_count": 1}', None)


@pytest.mark.asyncio
async def test_profile_review_is_nullable_on_existing_sessions(engine) -> None:
    step = next(migration.step for migration in MIGRATIONS if migration.version == "0007")
    async with engine.begin() as conn:
        await conn.execute(text("CREATE TABLE simple_agent_sessions (session_id TEXT PRIMARY KEY)"))
        await conn.execute(text("INSERT INTO simple_agent_sessions VALUES ('before-review')"))
        await step(conn, "sqlite")
        await step(conn, "sqlite")
        row = (await conn.execute(text("SELECT session_id, profile_review FROM simple_agent_sessions"))).one()
    assert tuple(row) == ("before-review", None)


async def _m0004(conn) -> None:
    step = next(migration.step for migration in MIGRATIONS if migration.version == "0004")
    await step(conn, "sqlite")


@pytest.mark.asyncio
async def test_the_alert_id_columns_reach_tables_created_before_them(engine) -> None:
    # A database from before 0005: a flagged case whose flag was acknowledged.
    async with engine.begin() as conn:
        await conn.execute(
            text("CREATE TABLE simple_agent_chat_sessions (session_id VARCHAR PRIMARY KEY, attention_required BOOLEAN)")
        )
        await conn.execute(
            text(
                "CREATE TABLE simple_agent_nurse_reviews "
                "(id VARCHAR PRIMARY KEY, session_id VARCHAR, alert_acknowledged_at TIMESTAMP)"
            )
        )
        await conn.execute(text("INSERT INTO simple_agent_chat_sessions VALUES ('s-1', 1)"))
        await conn.execute(text("INSERT INTO simple_agent_nurse_reviews VALUES ('r-1', 's-1', '2026-12-01 08:00:00')"))
        step = next(migration.step for migration in MIGRATIONS if migration.version == "0005")
        await step(conn, "sqlite")
        await step(conn, "sqlite")  # idempotent
        chat = (await conn.execute(text("SELECT attention_alert_id FROM simple_agent_chat_sessions"))).one()
        review = (await conn.execute(text("SELECT acknowledged_alert_id FROM simple_agent_nurse_reviews"))).one()

    # Additive only: no id is invented for the flag or its acknowledgement.
    assert (chat, review) == ((None,), (None,))


@pytest.mark.asyncio
async def test_a_decision_record_is_never_rewritten_but_can_be_deleted(engine) -> None:
    """Plan P0-07: what a case concluded is append-only at the database itself."""
    await _create_tables(engine)
    async with engine.begin() as conn:
        await apply_migrations(conn, "sqlite")
        step = next(migration.step for migration in MIGRATIONS if migration.version == "0006")
        await step(conn, "sqlite")  # idempotent
        await conn.execute(
            text(
                "INSERT INTO simple_agent_decision_records (session_id, version, recorded_at, proof_version, "
                "proposed_esi, verification_status, verification_problems, proof, sbar, content_sha256) "
                "VALUES ('s-1', 1, '2026-12-18 08:00:00', 'decision-proof/v1', 2, 'VERIFIED', '[]', '{}', '{}', 'x')"
            )
        )

    with pytest.raises(DBAPIError, match="append-only"):
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE simple_agent_decision_records SET proposed_esi = 5"))
    async with engine.begin() as conn:
        assert (await conn.execute(text("SELECT proposed_esi FROM simple_agent_decision_records"))).scalar() == 2
        await conn.execute(text("DELETE FROM simple_agent_decision_records"))
        assert (await conn.execute(text("SELECT COUNT(*) FROM simple_agent_decision_records"))).scalar() == 0


# -- readiness -------------------------------------------------------------------


@pytest_asyncio.fixture
async def probe(engine, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(routes_ops, "async_engine", engine)
    monkeypatch.setattr(routes_ops, "get_settings", lambda: SimpleNamespace(app_env="test", simple_agent_enabled=False))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_liveness_needs_no_dependencies(probe) -> None:
    response = await probe.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "env": "test"}


@pytest.mark.asyncio
async def test_readiness_refuses_traffic_until_the_schema_is_at_head(probe, engine) -> None:
    not_ready = await probe.get("/health/ready")
    assert not_ready.status_code == 503
    checks = {check["name"]: check["status"] for check in not_ready.json()["checks"]}
    assert checks["database"] == "ok" and checks["schema"] == "fail"

    await _create_tables(engine)
    async with engine.begin() as conn:
        await apply_migrations(conn, "sqlite")

    ready = await probe.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready" and body["schema_head"] == SCHEMA_HEAD
    assert {check["name"]: check["status"] for check in body["checks"]}["simple_agent_corpus"] == "skipped"


@pytest.mark.asyncio
async def test_readiness_requires_a_released_corpus_when_the_flow_is_enabled(probe, engine, monkeypatch) -> None:
    await _create_tables(engine)
    async with engine.begin() as conn:
        await apply_migrations(conn, "sqlite")
    monkeypatch.setattr(routes_ops, "get_settings", lambda: SimpleNamespace(app_env="test", simple_agent_enabled=True))
    monkeypatch.setattr(routes_ops, "peek_simple_agent_runtime", lambda: None)

    response = await probe.get("/health/ready")

    assert response.status_code == 503
    corpus = next(check for check in response.json()["checks"] if check["name"] == "simple_agent_corpus")
    assert corpus == {"name": "simple_agent_corpus", "status": "fail", "detail": "runtime not configured"}


@pytest.mark.asyncio
async def test_readiness_reports_the_agent_build_it_serves(probe, engine, monkeypatch) -> None:
    await _create_tables(engine)
    async with engine.begin() as conn:
        await apply_migrations(conn, "sqlite")
    release = load_corpus_from_sql_bundle().release
    monkeypatch.setattr(routes_ops, "get_settings", lambda: SimpleNamespace(app_env="test", simple_agent_enabled=True))
    runtime = SimpleNamespace(corpus_release=release, decision_policy={"allow_resource_estimate_for_esi": False})
    monkeypatch.setattr(routes_ops, "peek_simple_agent_runtime", lambda: runtime)

    response = await probe.get("/health/ready")

    assert response.status_code == 200
    fingerprint = response.json()["agent_fingerprint"]
    assert set(fingerprint) == set(FINGERPRINT_KEYS)
    assert fingerprint["index"] == release.release_id
    assert all(len(fingerprint[key]) == 64 for key in FINGERPRINT_KEYS if key.endswith("_sha256"))
