"""Liveness and readiness probes (roadmap P1).

- ``GET /health``: the process is up. Cheap, no dependencies -- what a
  container orchestrator restarts on. Unchanged contract for the CD smoke test.
- ``GET /health/ready``: this instance can safely take clinical traffic. It
  checks that the database answers, that its schema is at ``SCHEMA_HEAD``,
  and -- when the simple_agent pilot is enabled -- that the corpus is loaded
  under the release gate. Returns 503 with the failing check otherwise, so a
  load balancer never routes a patient to an instance that would fail them.
  With the pilot loaded it also reports the agent's build fingerprint (hashes
  only, see ``src/simple_agent/fingerprint.py``) so an evaluation run records
  exactly what it measured.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from src.agents.simple_agent_runtime import peek_simple_agent_runtime
from src.config import get_settings
from src.services.db import async_engine
from src.services.schema_migrations import SCHEMA_HEAD, applied_versions, pending_versions
from src.simple_agent.fingerprint import agent_fingerprint

router = APIRouter(tags=["Operations"])

CheckStatus = Literal["ok", "fail", "skipped"]


class LivenessDTO(BaseModel):
    status: Literal["ok"]
    env: str


class ReadinessCheckDTO(BaseModel):
    name: str
    status: CheckStatus
    detail: str | None = None


class CorpusReleaseDTO(BaseModel):
    release_id: str
    checksum: str
    allowed_authority_scopes: list[str]
    includes_non_clinical_criteria: bool
    counts: dict[str, int]
    excluded_atoms_by_scope: dict[str, int]
    checksum_algorithm: str
    legacy_release_id: str | None = None
    legacy_checksum: str | None = None


class AgentFingerprintDTO(BaseModel):
    prompt_sha256: str
    skill_sha256: str
    policy_version: str
    policy_sha256: str
    model: str
    embedding_model: str
    index: str
    environment_sha256: str


class ReadinessDTO(BaseModel):
    status: Literal["ready", "not_ready"]
    env: str
    schema_head: str
    checks: list[ReadinessCheckDTO]
    corpus_release: CorpusReleaseDTO | None = None
    agent_fingerprint: AgentFingerprintDTO | None = None


@router.get("/health", response_model=LivenessDTO)
async def health() -> LivenessDTO:
    return LivenessDTO(status="ok", env=get_settings().app_env)


async def _database_and_schema_checks() -> list[ReadinessCheckDTO]:
    try:
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            applied = await applied_versions(conn)
    except Exception as exc:  # noqa: BLE001 -- a probe reports, it never raises
        return [
            ReadinessCheckDTO(name="database", status="fail", detail=type(exc).__name__),
            ReadinessCheckDTO(name="schema", status="skipped", detail="database unreachable"),
        ]
    pending = pending_versions(applied)
    schema = (
        ReadinessCheckDTO(name="schema", status="ok", detail=f"at {SCHEMA_HEAD}")
        if not pending
        else ReadinessCheckDTO(name="schema", status="fail", detail=f"pending migrations: {', '.join(pending)}")
    )
    return [ReadinessCheckDTO(name="database", status="ok"), schema]


@router.get(
    "/health/ready",
    response_model=ReadinessDTO,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessDTO}},
)
async def readiness(response: Response) -> ReadinessDTO:
    settings = get_settings()
    checks = await _database_and_schema_checks()

    corpus_release: CorpusReleaseDTO | None = None
    fingerprint: AgentFingerprintDTO | None = None
    if settings.simple_agent_enabled:
        runtime = peek_simple_agent_runtime()
        release = runtime.corpus_release if runtime is not None else None
        if runtime is None:
            checks.append(ReadinessCheckDTO(name="simple_agent_corpus", status="fail", detail="runtime not configured"))
        elif release is None:
            checks.append(ReadinessCheckDTO(name="simple_agent_corpus", status="fail", detail="corpus has no release fingerprint"))
        else:
            corpus_release = CorpusReleaseDTO(**{k: v for k, v in release.as_dict().items() if k != "loaded_at"})
            fingerprint = AgentFingerprintDTO(**agent_fingerprint(release, policy=runtime.decision_policy))
            checks.append(ReadinessCheckDTO(name="simple_agent_corpus", status="ok", detail=release.release_id))
    else:
        checks.append(ReadinessCheckDTO(name="simple_agent_corpus", status="skipped", detail="SIMPLE_AGENT_ENABLED=false"))

    ready = all(check.status != "fail" for check in checks)
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessDTO(
        status="ready" if ready else "not_ready",
        env=settings.app_env,
        schema_head=SCHEMA_HEAD,
        checks=checks,
        corpus_release=corpus_release,
        agent_fingerprint=fingerprint,
    )
