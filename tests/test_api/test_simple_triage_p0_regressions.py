"""HTTP regressions for the P0 findings of the agent optimisation plan (§3.1).

P0-05: the patient-side alert must not depend on the model, and every
patient entry point -- including the message to staff -- goes through the
same deterministic screen.

P0-06: an ending without a proven criterion is recorded as what it is, not
as a proposal.

P0-07: a case's SBAR is what was verified when the case concluded; replacing
the runtime corpus must not rewrite history.

The agent runtime is a fake: what is under test is the routes' own contract.
Each request gets its own database session, as in the reliability suite.
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

import src.api.routes_nurse_simple as routes_nurse_simple
import src.api.routes_simple_triage as routes_simple_triage
from src.api.dependencies import get_current_nurse, get_current_patient
from src.main import app
from src.models.db_models import SimpleAgentCaseEvent, SimpleAgentChatSession, User
from src.services.db import POSTGRES_ONLY_TABLES, get_async_session
from src.simple_agent.outcome import status_for
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

PATIENT = User(id="patient-1", email="patient@test.local", full_name="Người bệnh", role="PATIENT")
NURSE = User(id="nurse-1", email="nurse1@test.local", full_name="Điều dưỡng Một", role="CLINICAL_NURSE")
TACHYPNEA_LOW_SPO2 = "atom:esi_2_danger_zone_tachypnea_low_spo2"


def open_finding(finding: str) -> pytest.MarkDecorator:
    """Strict xfail on the assertion; the fix that closes ``finding`` removes it."""
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"{finding} is open on the baseline")


def _turn(action: str = "ASK_NEXT", levels: list[int] | None = None, reasons: list[str] | None = None) -> dict[str, Any]:
    return {
        "message": "Bạn bị như vậy từ khi nào?" if action == "ASK_NEXT" else "Hồ sơ đã được chuyển cho điều dưỡng.",
        "decision": {
            "route": "TRIAGE",
            "action": action,
            "matched_esi_levels": levels or [],
            "concepts": [],
            "matched_atoms": [],
            # As the agent sets them (outcome.py).
            "status_v2": status_for("TRIAGE", action, min(levels) if levels else None),
            "status_reasons": reasons or [],
        },
    }


def _breathless_session() -> Session:
    """State a real turn would leave: two reported vitals meeting one ESI 2 branch."""
    return Session(
        concepts={"concept:shortness_of_breath"},
        concept_order=["concept:shortness_of_breath"],
        facts={"fact_target:respiratory_rate": 26, "fact_target:spo2": 92},
        seen_atom_ids=[TACHYPNEA_LOW_SPO2],
        history=[("patient", "tôi thấy khó thở"), ("agent", "Hồ sơ đã được chuyển cho điều dưỡng.")],
    )


class FakeRuntime:
    def __init__(self) -> None:
        self.corpus = load_corpus_from_sql_bundle()
        self.next_result: dict[str, Any] = _turn()
        self.exported = Session()
        self.calls = 0

    @property
    def corpus_release(self) -> Any:
        return self.corpus.release

    async def process_turn(self, session_id: str, message: str, restore: Session | None = None) -> dict[str, Any]:
        self.calls += 1
        return {"message": self.next_result["message"], "decision": dict(self.next_result["decision"])}

    def export_session(self, session_id: str) -> Session:
        return copy.deepcopy(self.exported)

    def has_hot_session(self, session_id: str) -> bool:
        return True

    def discard_session(self, session_id: str) -> None:
        return None


@pytest_asyncio.fixture
async def maker(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'p0.db'}", connect_args={"timeout": 15})
    tables = [table for table in SQLModel.metadata.sorted_tables if table.name not in POSTGRES_ONLY_TABLES]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: SQLModel.metadata.create_all(sync_conn, tables=tables))
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        for user in (PATIENT, NURSE):
            session.add(User(id=user.id, email=user.email, full_name=user.full_name, role=user.role))
        await session.commit()
    yield session_maker
    await engine.dispose()


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> FakeRuntime:
    fake = FakeRuntime()
    settings = SimpleNamespace(simple_agent_enabled=True, simple_agent_unacknowledged_alert_minutes=5)
    monkeypatch.setattr(routes_simple_triage, "get_simple_agent_runtime", lambda: fake)
    monkeypatch.setattr(routes_nurse_simple, "get_simple_agent_runtime", lambda: fake)
    monkeypatch.setattr(routes_simple_triage, "get_settings", lambda: settings)
    monkeypatch.setattr(routes_nurse_simple, "get_settings", lambda: settings)
    return fake


@pytest_asyncio.fixture
async def client(maker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncClient]:
    async def _session_override() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    async def _patient() -> User:
        return PATIENT

    async def _nurse() -> User:
        return NURSE

    app.dependency_overrides[get_async_session] = _session_override
    app.dependency_overrides[get_current_patient] = _patient
    app.dependency_overrides[get_current_nurse] = _nurse
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


async def _events(maker: async_sessionmaker[AsyncSession], session_id: str) -> list[str]:
    async with maker() as session:
        rows = (
            await session.exec(
                select(SimpleAgentCaseEvent)
                .where(SimpleAgentCaseEvent.session_id == session_id)
                .order_by(SimpleAgentCaseEvent.id)
            )
        ).all()
    return [row.event_type for row in rows]


async def _event_payloads(maker: async_sessionmaker[AsyncSession], session_id: str) -> dict[str, dict[str, Any]]:
    async with maker() as session:
        rows = (
            await session.exec(select(SimpleAgentCaseEvent).where(SimpleAgentCaseEvent.session_id == session_id))
        ).all()
    return {row.event_type: dict(row.payload or {}) for row in rows}


async def _case(maker: async_sessionmaker[AsyncSession], session_id: str) -> SimpleAgentChatSession:
    async with maker() as session:
        row = (
            await session.exec(select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == session_id))
        ).first()
    assert row is not None
    return row


# -- P0-05: the alert path does not wait for the model ------------------------


@pytest.mark.asyncio
@open_finding("P0-05")
async def test_p0_05_a_flagged_opening_answers_without_calling_the_model(client, runtime) -> None:
    response = await client.post("/api/v1/simple-triage/start", json={"message": "con tôi đang co giật"})

    assert response.status_code == 200
    body = response.json()
    assert body["message"].startswith("Lưu ý an toàn") and "115" in body["message"]
    assert body["decision"]["safety_alert"]["rule_id"] == "SA_SCREEN_SEIZURE_V1"
    assert runtime.calls == 0


@pytest.mark.asyncio
@open_finding("P0-05")
async def test_p0_05_a_flagged_later_turn_answers_without_calling_the_model(client, runtime) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau bụng"})
    session_id = opened.json()["session_id"]
    assert runtime.calls == 1

    flagged = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "mẹ tôi vừa nôn ra máu"})

    assert flagged.status_code == 200
    assert flagged.json()["message"].startswith("Lưu ý an toàn")
    assert runtime.calls == 1


@pytest.mark.asyncio
@open_finding("P0-05")
async def test_p0_05_a_message_to_staff_goes_through_the_emergency_screen(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_INCOMPLETE")
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau họng"})
    session_id = opened.json()["session_id"]
    assert (await _case(maker, session_id)).status == "COMPLETED"

    sent = await client.post(
        f"/api/v1/simple-triage/chat/{session_id}/message-to-staff",
        json={"content": "Con tôi đang co giật", "client_message_id": "staff-0001-seizure"},
    )

    assert sent.status_code == 201
    body = sent.json()
    assert (body.get("safety_alert") or {}).get("rule_id") == "SA_SCREEN_SEIZURE_V1"
    assert "115" in (body.get("safety_message") or "")
    assert (await _case(maker, session_id)).attention_required is True
    assert "CASE_FLAGGED" in await _events(maker, session_id)


# -- P0-06: only a proven level is recorded as a proposal ---------------------


@pytest.mark.asyncio
async def test_p0_06_a_proven_level_is_recorded_as_the_proposal(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [2])
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})
    session_id = opened.json()["session_id"]

    events = await _event_payloads(maker, session_id)
    assert "INSUFFICIENT_EVIDENCE_RECORDED" not in events
    proposal = events["AI_PROPOSAL_RECORDED"]
    assert (proposal["ai_proposed_esi"], proposal["status_v2"], proposal["status_reasons"]) == (2, "PROPOSED", [])


@pytest.mark.asyncio
async def test_p0_06_an_ending_without_proof_is_not_recorded_as_a_proposal(client, runtime, maker) -> None:
    reasons = ["NO_PROVEN_CRITERION", "RESOURCE_COUNT_NEEDS_CLINICIAN", "PATIENT_STOPPED"]
    runtime.next_result = _turn("RETURN_INCOMPLETE", reasons=reasons)
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau ngực trái"})
    session_id = opened.json()["session_id"]

    events = await _event_payloads(maker, session_id)
    assert "AI_PROPOSAL_RECORDED" not in events
    ending = events["INSUFFICIENT_EVIDENCE_RECORDED"]
    assert (ending["ai_proposed_esi"], ending["status_v2"], ending["status_reasons"]) == (
        None,
        "INSUFFICIENT_EVIDENCE",
        reasons,
    )
    # The case still reaches the nurse queue, without a level.
    assert (await _case(maker, session_id)).status == "COMPLETED"


# -- P0-07: history is read from what was verified, not rebuilt ---------------


def _replace_corpus_release(runtime: FakeRuntime) -> None:
    """Swap in a later release whose wording of the same criterion changed."""
    corpus = load_corpus_from_sql_bundle()
    corpus.fact_by_id["fact_target:respiratory_rate"]["name"] = "Tên trường đã đổi ở bản phát hành mới"
    corpus.atom_by_id[TACHYPNEA_LOW_SPO2]["retrieval"]["text"] = "Criterion text rewritten in a later release."
    corpus.release = dataclasses.replace(
        corpus.release, release_id="simple-corpus-000000000000", checksum="0" * 64
    )
    runtime.corpus = corpus


@pytest.mark.asyncio
@open_finding("P0-07")
async def test_p0_07_a_new_corpus_release_does_not_rewrite_a_concluded_sbar(client, runtime) -> None:
    runtime.exported = _breathless_session()
    runtime.next_result = _turn("RETURN_MATCH", [2])
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})
    session_id = opened.json()["session_id"]
    nurse_before = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["sbar"]
    patient_before = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["sbar"]
    assert nurse_before is not None and patient_before is not None

    _replace_corpus_release(runtime)

    nurse_after = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["sbar"]
    patient_after = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["sbar"]
    assert nurse_after == nurse_before
    assert patient_after == patient_before
