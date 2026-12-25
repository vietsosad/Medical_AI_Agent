"""HTTP regressions for the P0 findings of the agent optimisation plan (§3.1).

P0-05: the patient-side alert must not depend on the model, and every
patient entry point -- including the message to staff -- goes through the
same deterministic screen.

P0-06: an ending without a proven criterion is recorded as what it is, not
as a proposal.

P0-07: a case's SBAR is what was verified when the case concluded; replacing
the runtime corpus must not rewrite history, and a case with no record is
shown as unverified, never rebuilt (T16).

T15: a nurse who closes a case while the model answers has the last word.

G3: the patient's client gets an allowlist of each turn (patient_view.py); the
trace stays in the stored snapshot that staff and the evaluation read.

The agent runtime is a fake: what is under test is the routes' own contract.
Each request gets its own database session, as in the reliability suite.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

import src.api.routes_nurse_simple as routes_nurse_simple
import src.api.routes_simple_triage as routes_simple_triage
from src.agents.simple_agent_runtime import SimpleAgentRuntime
from src.api.dependencies import get_current_nurse, get_current_patient
from src.main import app
from src.models.db_models import (
    EHRProfile,
    SimpleAgentCaseEvent,
    SimpleAgentChatMessage,
    SimpleAgentChatSession,
    SimpleAgentDecisionRecord,
    SimpleAgentNurseReview,
    User,
)
from src.services.db import POSTGRES_ONLY_TABLES, get_async_session
from src.simple_agent.agent import SimpleTriageAgent
from src.simple_agent.danger_reader import NOTHING_SEEN, SIGN_FOUND, DangerReading
from src.simple_agent.emergency_screen import EmergencySignal
from src.simple_agent.outcome import status_for
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

PATIENT = User(id="patient-1", email="patient@test.local", full_name="Người bệnh", role="PATIENT")
NURSE = User(id="nurse-1", email="nurse1@test.local", full_name="Điều dưỡng Một", role="CLINICAL_NURSE")
TACHYPNEA_LOW_SPO2 = "atom:esi_2_danger_zone_tachypnea_low_spo2"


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
        self.restored: Session | None = None
        self.discarded: list[str] = []
        self.calls = 0
        # Run once while the model "answers": what staff do meanwhile (T15).
        self.during_turn: Callable[[], Awaitable[None]] | None = None
        self.reading = DangerReading(NOTHING_SEEN)
        self.during_reading: Callable[[], Awaitable[None]] | None = None

    @property
    def corpus_release(self) -> Any:
        return self.corpus.release

    async def process_turn(self, session_id: str, message: str, restore: Session | None = None) -> dict[str, Any]:
        self.calls += 1
        self.restored = restore
        if restore:
            self.exported.reviewed_profile = restore.reviewed_profile
            self.exported.card_gender = restore.card_gender
            self.exported.card_relationship = restore.card_relationship
        if self.during_turn is not None:
            meanwhile, self.during_turn = self.during_turn, None
            await meanwhile()
        return {"message": self.next_result["message"], "decision": dict(self.next_result["decision"])}

    async def read_danger(self, message: str, *, question: str | None = None) -> DangerReading:
        if self.during_reading is not None:
            meanwhile, self.during_reading = self.during_reading, None
            await meanwhile()
        return self.reading

    def export_session(self, session_id: str) -> Session:
        return copy.deepcopy(self.exported)

    def has_hot_session(self, session_id: str) -> bool:
        return True

    def discard_session(self, session_id: str) -> None:
        self.discarded.append(session_id)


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


@pytest_asyncio.fixture
async def selected_card(maker):
    async with maker() as db:
        db.add_all([
            EHRProfile(id="primary", user_id=PATIENT.id, is_primary=True, age=40, gender="MALE"),
            EHRProfile(id="family", user_id=PATIENT.id, full_name="Bà An", relationship_type="PARENT",
                       age=68, gender="FEMALE", height_cm=160, weight_kg=64, chronic_conditions=["Tăng huyết áp"],
                       allergies=["Penicillin"], daily_medications=["Thuốc cũ"], phone_number="0900000000"),
            EHRProfile(id="foreign", user_id=NURSE.id, full_name="Never disclose", age=50),
        ])
        await db.commit()
    return {"message": "tôi bị đau họng", "profile_id": "family", "client_message_id": "first-message"}


async def _review(client, url, body, *, changed=False, action="CONFIRM"):
    response = await client.post(url, json=body)
    assert response.status_code == 409, response.text
    assert response.headers["cache-control"] == "no-store"
    detail = response.json()["detail"]
    assert detail["code"] == "PROFILE_REVIEW_REQUIRED" and detail["changed"] is changed
    assert detail["name"] == "Bà An" and "0900000000" not in response.text
    return detail["context"], {**body, "profile_review": {"revision": detail["revision"], "action": action}}


async def _edit_ehr(client, *, dosage="10 mg"):
    response = await client.put("/api/v1/profiles/family/ehr-lite", json={
        "patient_id": "family", "age": 69, "height_cm": 160, "weight_kg": 60,
        "chronic_conditions": ["Hen suyễn"], "allergies": [{"type": "FOOD", "name": "Lạc", "severity": "HIGH"}],
        "current_medications": [{"name": "Thuốc mới", "dosage": dosage, "frequency": "Buổi sáng"}],
    })
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_real_runtime_refreshes_the_question_writer_after_an_ehr_edit(client, runtime, selected_card, monkeypatch):
    # Keep the patient route, session persistence, corpus, tools and decision
    # engine real. Stub only the external model calls.
    prompts = []

    def understand(tools, message):
        tools.search_clinical_concepts(message)
        tools.record_concept(concept_id="concept:abdominal_pain", subject="SELF", status="ASSERTED")
        tools.finish_turn(intent="TRIAGE")

    def phrase(kind, context):
        assert kind == "question"
        prompts.append(context["profile_hints"])
        return "Bạn mô tả thêm cơn đau được không?"

    agent = SimpleTriageAgent(
        corpus=runtime.corpus, embedder=lambda _: np.zeros(1536, dtype=np.float32),
        understanding_fn=understand, phraser=phrase,
    )
    real_runtime = SimpleAgentRuntime(agent)
    monkeypatch.setattr(routes_simple_triage, "get_simple_agent_runtime", lambda: real_runtime)
    start = "/api/v1/simple-triage/start"
    _, body = await _review(client, start, {**selected_card, "message": "Tôi đau bụng"})
    sid = (await client.post(start, json=body)).json()["session_id"]
    assert real_runtime.export_session(sid).reviewed_profile is None
    await _edit_ehr(client)
    chat = f"/api/v1/simple-triage/chat/{sid}"
    _, next_body = await _review(client, chat, {"message": "Tôi còn đau bụng"}, changed=True)
    assert len(prompts) == 1
    assert (await client.post(chat, json=next_body)).status_code == 200
    assert [prompt["age_years"] for prompt in prompts] == [68, 69]
    assert [prompt["history_topics"] for prompt in prompts] == [["hypertension"], ["asthma_or_copd"]]
    assert "Thuốc mới" not in str(prompts) and "Bà An" not in str(prompts)
    assert real_runtime.export_session(sid).facts == {}


@pytest.mark.asyncio
async def test_review_is_bound_to_the_selected_card_and_rechecked_even_on_a_warm_worker(client, runtime, selected_card):
    start = "/api/v1/simple-triage/start"
    context, body = await _review(client, start, selected_card)
    assert runtime.calls == 0 and context["bmi"] == 25 and context["age"] == 68
    assert context["allergies"] == ["Penicillin"]
    opened = (await client.post(start, json=body)).json()
    sid = opened["session_id"]
    assert "profile_review" not in opened["decision"]
    assert runtime.restored.active_profile.age == 68 and runtime.restored.card_relationship == "PARENT"
    assert runtime.restored.facts == {}
    chat = f"/api/v1/simple-triage/chat/{sid}"
    assert (await client.post(chat, json={"message": "Từ hôm qua"})).status_code == 200
    assert runtime.restored.active_profile.age == 68
    await _edit_ehr(client)
    turn = {"message": "Còn hơi mệt", "client_message_id": "second-report"}
    changed, retry = await _review(client, chat, turn, changed=True)
    assert changed["daily_medications"] == ["Thuốc mới (10 mg, Buổi sáng)"]
    assert changed["allergies"] == ["Lạc (mức cao)"] and changed["age"] == 69
    await _edit_ehr(client, dosage="20 mg")
    _, retry = await _review(client, chat, retry, changed=True)
    assert runtime.calls == 2
    assert (await client.post(chat, json=retry)).status_code == 200
    assert runtime.restored.active_profile.daily_medications == ("Thuốc mới (20 mg, Buổi sáng)",)
    assert (await client.post(chat, json=retry)).status_code == 200
    assert runtime.calls == 3
    detail = (await client.get(f"/api/v1/simple-triage/sessions/{sid}")).json()
    assert detail["profile_review_action"] == "CONFIRM" and detail["turn_count"] == 3
    assert len(detail["messages"]) == 6 and "Thuốc mới" not in str(detail["messages"])


@pytest.mark.asyncio
async def test_stale_during_generation_drops_turn_and_skip_never_restores_old_gender(client, runtime, selected_card):
    start = "/api/v1/simple-triage/start"
    _, body = await _review(client, start, selected_card)
    sid = (await client.post(start, json=body)).json()["session_id"]
    chat = f"/api/v1/simple-triage/chat/{sid}"
    runtime.during_turn = lambda: _edit_ehr(client)
    _, retry = await _review(client, chat, {"message": "Từ sáng", "client_message_id": "edit-in-flight"},
                             changed=True, action="SKIP")
    assert runtime.discarded == [sid]
    assert (await client.get(f"/api/v1/simple-triage/sessions/{sid}")).json()["turn_count"] == 1
    assert (await client.post(chat, json=retry)).status_code == 200
    assert runtime.restored.active_profile is None and runtime.restored.card_gender is None
    runtime.has_hot_session = lambda _sid: False
    assert (await client.post(chat, json={"message": "Vẫn mệt"})).status_code == 200
    assert runtime.restored.active_profile is None and runtime.restored.card_relationship is None
    assert (await client.get(f"/api/v1/simple-triage/sessions/{sid}")).json()["profile_review_action"] == "SKIP"


@pytest.mark.asyncio
async def test_foreign_anonymous_removed_and_emergency_cards(client, runtime, selected_card, maker):
    start = "/api/v1/simple-triage/start"
    foreign = {**selected_card, "profile_id": "foreign"}
    denied = await client.post(start, json=foreign)
    assert denied.status_code == 404 and "Never disclose" not in denied.text and runtime.calls == 0
    assert (await client.post(start, json={"message": "Đau họng"})).status_code == 200
    assert runtime.restored is None
    _, body = await _review(client, start, selected_card)
    sid = (await client.post(start, json=body)).json()["session_id"]
    async with maker() as db:
        await db.delete(await db.get(EHRProfile, "family"))
        await db.commit()
    assert (await client.post(f"/api/v1/simple-triage/chat/{sid}", json={"message": "Từ sáng"})).status_code == 200
    assert runtime.restored.active_profile is None and runtime.restored.card_gender is None
    assert (await client.get(f"/api/v1/simple-triage/sessions/{sid}")).json()["profile_id"] is None
    for card in ("primary", "foreign"):
        urgent = await client.post(start, json={
            "message": "con tôi ngất xỉu", "profile_id": card, "profile_review": {"revision": "expired"},
        })
        assert urgent.status_code == 200 and "115" in urgent.json()["message"]
    assert runtime.calls == 3


@pytest.mark.asyncio
async def test_confirmed_history_is_frozen_in_background_and_live_nurse_view_is_separate(client, runtime, selected_card):
    start = "/api/v1/simple-triage/start"
    _, body = await _review(client, start, selected_card)
    runtime.exported = _breathless_session()
    runtime.next_result = _turn("RETURN_MATCH", [2])
    sid = (await client.post(start, json=body)).json()["session_id"]
    path = f"/api/v1/nurse-simple/cases/{sid}"
    before = (await client.get(path)).json()
    assert "Thuốc cũ" in before["sbar"]["background"]
    assert "Thuốc cũ" not in str(before["sbar"]["citations"])
    await _edit_ehr(client)
    after = (await client.get(path)).json()
    assert after["sbar"] == before["sbar"]
    assert after["patient"]["profile"]["daily_medications"] == ["Thuốc mới (10 mg, Buổi sáng)"]
    assert after["patient"]["profile"]["allergies"] == ["Lạc (mức cao)"]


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


async def _stored_decisions(maker: async_sessionmaker[AsyncSession], session_id: str) -> list[dict[str, Any]]:
    """The audit snapshots of the case's AGENT turns, oldest first (patient_view.py)."""
    async with maker() as session:
        rows = (
            await session.exec(
                select(SimpleAgentChatMessage)
                .where(SimpleAgentChatMessage.session_id == session_id, SimpleAgentChatMessage.sender == "AGENT")
                .order_by(SimpleAgentChatMessage.turn_index)
            )
        ).all()
    return [dict(row.decision_snapshot or {}) for row in rows]


async def _case(maker: async_sessionmaker[AsyncSession], session_id: str) -> SimpleAgentChatSession:
    async with maker() as session:
        row = (
            await session.exec(select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == session_id))
        ).first()
    assert row is not None
    return row


# -- P0-05: the alert path does not wait for the model ------------------------


@pytest.mark.asyncio
async def test_p0_05_a_flagged_opening_answers_without_calling_the_model(client, runtime) -> None:
    response = await client.post("/api/v1/simple-triage/start", json={"message": "con tôi đang co giật"})

    assert response.status_code == 200
    body = response.json()
    assert body["message"].startswith("Lưu ý an toàn") and "115" in body["message"]
    assert body["decision"]["safety_alert"]["rule_id"] == "SA_SCREEN_SEIZURE_V1"
    assert runtime.calls == 0


@pytest.mark.asyncio
async def test_p0_05_a_flagged_later_turn_answers_without_calling_the_model(client, runtime) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau bụng"})
    session_id = opened.json()["session_id"]
    assert runtime.calls == 1

    flagged = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "mẹ tôi vừa nôn ra máu"})

    assert flagged.status_code == 200
    assert flagged.json()["message"].startswith("Lưu ý an toàn")
    assert runtime.calls == 1


@pytest.mark.asyncio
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
    assert (body["message_recorded"], body["handoff_confirmed"]) == (True, True)

    retried = await client.post(
        f"/api/v1/simple-triage/chat/{session_id}/message-to-staff",
        json={"content": "Con tôi đang co giật", "client_message_id": "staff-0001-seizure"},
    )
    assert retried.status_code == 201
    assert retried.json()["safety_message"] == body["safety_message"]
    assert (await _events(maker, session_id)).count("CASE_FLAGGED") == 1


@pytest.mark.asyncio
async def test_p0_05_an_ordinary_message_to_staff_is_unchanged(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_INCOMPLETE")
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau họng"})
    session_id = opened.json()["session_id"]

    sent = await client.post(
        f"/api/v1/simple-triage/chat/{session_id}/message-to-staff",
        json={"content": "Tôi đã đỡ hơn một chút", "client_message_id": "staff-0002-better"},
    )

    assert sent.status_code == 201
    body = sent.json()
    assert (body["safety_alert"], body["safety_message"], body["message_recorded"]) == (None, None, True)
    assert (await _case(maker, session_id)).attention_required is False


@pytest.mark.asyncio
async def test_p0_05_a_flagged_message_to_staff_that_cannot_be_delivered_still_gets_the_guidance(
    client, runtime, maker
) -> None:
    interviewing = (await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau bụng"})).json()
    runtime.next_result = _turn("RETURN_INCOMPLETE")
    closed = (await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau họng"})).json()
    await _set_review(maker, closed["session_id"], review_status="HANDED_OFF")

    replies = [
        await client.post(
            f"/api/v1/simple-triage/chat/{case['session_id']}/message-to-staff",
            json={"content": "Con tôi đang co giật", "client_message_id": f"staff-{index}-seizure"},
        )
        for index, case in enumerate((interviewing, closed))
    ]

    for reply in replies:
        assert reply.status_code == 200
        body = reply.json()
        assert body["safety_alert"]["rule_id"] == "SA_SCREEN_SEIZURE_V1" and "115" in body["safety_message"]
        assert (body["message_recorded"], body["handoff_confirmed"]) == (False, False)
        assert "đã được đánh dấu" not in body["safety_message"]
    assert "đóng lại" in replies[1].json()["safety_message"]
    for case in (interviewing, closed):
        assert "CASE_FLAGGED" not in await _events(maker, case["session_id"])


async def _set_review(maker: async_sessionmaker[AsyncSession], session_id: str, **values: Any) -> None:
    async with maker() as session:
        await session.execute(
            update(SimpleAgentNurseReview).where(SimpleAgentNurseReview.session_id == session_id).values(**values)
        )
        await session.commit()


@pytest.mark.asyncio
async def test_p0_05_the_interview_of_a_flagged_case_is_held_and_says_where_the_case_is(client, runtime, maker) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "con tôi ngất xỉu"})
    session_id = opened.json()["session_id"]
    assert "tạm dừng các câu hỏi" in opened.json()["message"]

    async def _say(text: str) -> dict[str, Any]:
        response = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": text})
        assert response.status_code == 200
        return response.json()

    queued = await _say("cháu 5 tuổi")
    alert_id = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["alert_id"]
    acknowledged = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/acknowledge-alert", json={"alert_id": alert_id}
    )
    assert acknowledged.status_code == 200
    seen = await _say("cháu vẫn mệt")
    version = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["case_version"]
    claimed = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": version, "action": "CLAIM"}
    )
    assert claimed.status_code == 200
    taken = await _say("cháu đã tỉnh hơn")

    # Never a model question while the alert stands; each reply says truthfully where the case is.
    assert runtime.calls == 0
    assert all("reason" not in reply["decision"] for reply in (queued, seen, taken))
    held = (await _stored_decisions(maker, session_id))[1:]
    assert [decision["reason"] for decision in held] == ["INTERVIEW_HELD_FOR_STAFF"] * 3
    assert "đang chờ điều dưỡng trực tiếp nhận" in queued["message"]
    assert "đã thấy cảnh báo" in seen["message"]
    assert "đã nhận ca" in taken["message"]
    assert all("115" in reply["message"] and "safety_alert" not in reply["decision"] for reply in (queued, seen, taken))
    assert (await _case(maker, session_id)).turn_count == 4


@pytest.mark.asyncio
async def test_p0_05_a_database_outage_still_shows_the_guidance_and_confirms_nothing(
    client, runtime, maker, monkeypatch
) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau bụng"})
    session_id = opened.json()["session_id"]

    async def _database_down() -> AsyncIterator[AsyncSession]:
        async with maker() as session:

            async def _fail() -> None:
                raise OperationalError("COMMIT", {}, ConnectionError("database is down"))

            monkeypatch.setattr(session, "commit", _fail)
            yield session

    app.dependency_overrides[get_async_session] = _database_down
    flagged_start = await client.post("/api/v1/simple-triage/start", json={"message": "con tôi đang co giật"})
    flagged_turn = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "mẹ tôi vừa nôn ra máu"})

    for response, expected_id in ((flagged_start, None), (flagged_turn, session_id)):
        assert response.status_code == 200
        body = response.json()
        assert body["session_id"] == expected_id
        assert body["message"].startswith("Lưu ý an toàn") and "115" in body["message"]
        # Only a committed flag may be called a handoff.
        assert "chưa xác nhận" in body["message"] and "đã được đánh dấu" not in body["message"]
        decision = body["decision"]
        assert (decision["handoff_confirmed"], decision["turn_recorded"], decision["degraded"]) == (False, False, True)
    assert runtime.calls == 1  # the unflagged opening, before the outage
    assert await _events(maker, session_id) == []

    # An unflagged message is not dressed up as an alert: the outage stays an error.
    with pytest.raises(OperationalError):
        await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau họng"})


@pytest.mark.asyncio
async def test_p0_05_a_flagged_message_after_the_interview_still_reaches_staff(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_INCOMPLETE")
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau họng"})
    session_id = opened.json()["session_id"]

    benign = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "còn hơi ho"})
    flagged = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "tôi vừa ngất xỉu"})

    assert benign.status_code == 400
    assert flagged.status_code == 200
    body = flagged.json()
    assert body["message"].startswith("Lưu ý an toàn")
    assert (body["decision"]["handoff_confirmed"], body["decision"]["turn_recorded"]) == (True, True)
    case = await _case(maker, session_id)
    assert case.attention_required is True and case.status == "COMPLETED"
    assert "CASE_FLAGGED" in await _events(maker, session_id)


@pytest.mark.asyncio
async def test_p0_05_a_closed_case_gives_the_guidance_without_claiming_a_handoff(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_INCOMPLETE")
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau họng"})
    session_id = opened.json()["session_id"]
    await _set_review(maker, session_id, review_status="HANDED_OFF")

    flagged = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "tôi vừa ngất xỉu"})

    assert flagged.status_code == 200
    body = flagged.json()
    assert "115" in body["message"] and "đóng lại" in body["message"]
    assert "đã được đánh dấu" not in body["message"]
    assert (body["decision"]["handoff_confirmed"], body["decision"]["turn_recorded"]) == (False, False)
    assert "CASE_FLAGGED" not in await _events(maker, session_id)
    assert (await _case(maker, session_id)).attention_required is False


# -- P0-06: only a proven level is recorded as a proposal ---------------------


@pytest.mark.asyncio
async def test_p0_06_a_proven_level_is_recorded_as_the_proposal(client, runtime, maker) -> None:
    runtime.exported = _breathless_session()
    runtime.next_result = _turn("RETURN_MATCH", [2])
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})
    session_id = opened.json()["session_id"]

    events = await _event_payloads(maker, session_id)
    assert "INSUFFICIENT_EVIDENCE_RECORDED" not in events
    proposal = events["AI_PROPOSAL_RECORDED"]
    assert (proposal["ai_proposed_esi"], proposal["status_v2"], proposal["status_reasons"]) == (2, "PROPOSED", [])
    assert (proposal["verification"], proposal["decision_record_version"]) == ("VERIFIED", 1)


@pytest.mark.asyncio
async def test_p0_06_a_level_its_proof_does_not_support_is_withheld(client, runtime, maker) -> None:
    """Defence in depth: whatever the agent returns, an unproven level never reaches the nurse."""
    runtime.next_result = _turn("RETURN_MATCH", [2])  # the case's facts prove nothing
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})
    session_id = opened.json()["session_id"]

    decision = opened.json()["decision"]
    assert (decision["status_v2"], decision["matched_esi_levels"]) == ("INSUFFICIENT_EVIDENCE", [])
    assert "status_reasons" not in decision  # reason codes stay in the audit snapshot
    assert (await _stored_decisions(maker, session_id))[-1]["status_reasons"][-1] == "PROOF_NOT_VERIFIED"
    events = await _event_payloads(maker, session_id)
    assert "AI_PROPOSAL_RECORDED" not in events
    ending = events["INSUFFICIENT_EVIDENCE_RECORDED"]
    assert (ending["ai_proposed_esi"], ending["withheld_esi"], ending["verification"]) == (
        None,
        2,
        "PROPOSAL_WITHHELD",
    )
    assert "NO_EVIDENCE" in ending["verification_problems"]
    assert (await _case(maker, session_id)).ai_proposed_esi is None
    sbar = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["sbar"]
    assert (sbar["kind"], sbar["proposed_esi"], sbar["citations"]) == ("INTAKE", None, [])
    assert "không qua bước kiểm chứng" in sbar["record"]["note"]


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
    assert nurse_after["kind"] == "PROPOSAL" and nurse_after["citations"][0]["atom_id"] == TACHYPNEA_LOW_SPO2
    assert nurse_after["record"]["source"] == "DECISION_RECORD"
    assert nurse_after["record"]["release_id"] != runtime.corpus.release.release_id


@pytest.mark.asyncio
async def test_t16_a_case_concluded_without_a_record_is_unverified_not_rebuilt(client, runtime, maker) -> None:
    """Plan T16: no record, no grounds -- never criteria cited from today's corpus."""
    runtime.exported = _breathless_session()
    runtime.next_result = _turn("RETURN_MATCH", [2])
    session_id = (await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})).json()[
        "session_id"
    ]
    async with maker() as session:  # as a case concluded before records existed
        await session.execute(delete(SimpleAgentDecisionRecord).where(SimpleAgentDecisionRecord.session_id == session_id))
        await session.commit()

    sbar = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["sbar"]

    assert (sbar["kind"], sbar["proposed_esi"], sbar["citations"]) == ("UNVERIFIED_PROPOSAL", None, [])
    assert "không được dựng lại bằng kho tiêu chí hiện tại" in sbar["assessment"]
    assert (sbar["record"]["source"], sbar["record"]["verification"]) == ("NO_RECORD", "UNVERIFIED")
    assert sbar["record"]["note"].startswith("Chưa xác minh")



# -- G3: what the patient's client receives (plan §7.1) ---------------------------


@pytest.mark.asyncio
async def test_g3_the_patient_never_receives_the_trace_but_the_audit_keeps_it(client, runtime, maker) -> None:
    trace = {
        "reason": "ASKING_FOR_ONSET",
        "tool_calls": [{"tool": "search_clinical_concepts", "arguments": {"query": "đau bụng"}, "result": {}}],
        "retrieved_atoms_this_turn": [{"atom_id": TACHYPNEA_LOW_SPO2, "score": 0.91, "confident_enough_to_ask": True}],
        "retrieval_query": "đau bụng dữ dội từ sáng",
        "rejected_candidates": [{"esi_level": 3, "reason": "NOT_THE_MOST_URGENT"}],
    }
    asking = _turn()
    runtime.next_result = {"message": asking["message"], "decision": {**asking["decision"], **trace}}
    hidden = set(trace) | {"corpus_release", "status_reasons"}

    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi bị đau bụng"})
    session_id = opened.json()["session_id"]
    answered = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "từ sáng nay"})
    history = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["messages"]

    shown = [opened.json()["decision"], answered.json()["decision"], *(row["decision_snapshot"] for row in history)]
    assert all(not set(decision) & hidden for decision in shown)
    # What the conversation runs on is still there.
    assert opened.json()["decision"]["action"] == "ASK_NEXT"
    assert [row["sender"] for row in history] == ["PATIENT", "AGENT", "PATIENT", "AGENT"]
    assert history[0]["decision_snapshot"] == {}

    # The audit record is whole: staff and the evaluation read it there.
    stored = await _stored_decisions(maker, session_id)
    assert len(stored) == 2
    assert all(decision["tool_calls"] == trace["tool_calls"] for decision in stored)
    assert all(decision["retrieval_query"] == trace["retrieval_query"] for decision in stored)
    assert stored[0]["corpus_release"]["release_id"] == runtime.corpus.release.release_id


# -- T15: the nurse's decision during a model turn ---------------------------------


class _AnotherWorker:
    """Turn locks are per process: a second worker does not wait on this one's."""

    @contextlib.asynccontextmanager
    async def hold(self, key: Any) -> AsyncIterator[None]:
        yield


async def _nurse_closes(client: AsyncClient, session_id: str, final_esi: int) -> None:
    version = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["case_version"]
    claimed = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": version, "action": "CLAIM"}
    )
    assert claimed.status_code == 200
    decided = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/decision",
        json={
            "version": claimed.json()["case_version"],
            "decision_type": "ADJUST_ESI",
            "final_esi": final_esi,
            "reason_code": "ADDITIONAL_CLINICAL_JUDGMENT",
            "note": "Khám trực tiếp tại quầy tiếp đón.",
        },
    )
    assert decided.status_code == 200


@pytest.mark.asyncio
async def test_t15_a_nurse_decision_made_while_the_model_answers_has_the_last_word(
    client, runtime, maker, monkeypatch
) -> None:
    """Worker A waits on the model. Worker B records a flagged message; a nurse takes the case and closes it."""
    monkeypatch.setattr(routes_simple_triage, "_turn_locks", _AnotherWorker())
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})
    session_id = opened.json()["session_id"]

    async def meanwhile() -> None:
        flagged = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "tôi vừa ngất xỉu"})
        assert flagged.json()["decision"]["status_v2"] == "ALERT"
        await _nurse_closes(client, session_id, final_esi=3)

    runtime.during_turn = meanwhile
    runtime.exported = _breathless_session()  # the model would have proven ESI 2
    runtime.next_result = _turn("RETURN_MATCH", [2])
    answered = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "thở 26 lần, SpO2 92"})

    assert answered.status_code == 200
    assert "đã được điều dưỡng xử lý và đóng lại" in answered.json()["message"]
    assert answered.json()["decision"]["action"] == "RESPOND"
    # The model's conclusion is dropped: no AI level, no proposal event, no record.
    case = await _case(maker, session_id)
    assert (case.ai_proposed_esi, case.matched_esi_levels, case.status) == (None, [], "ACTIVE")
    events = await _events(maker, session_id)
    assert "AI_PROPOSAL_RECORDED" not in events and events[-1] == "DECISION_RECORDED"
    async with maker() as db:
        assert (await db.exec(select(SimpleAgentDecisionRecord))).all() == []
    # Every turn keeps its own index, the dropped one included, and says why.
    history = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert [row["turn_index"] for row in history["messages"]] == [0, 0, 1, 1, 2, 2]
    assert (await _stored_decisions(maker, session_id))[-1]["reason"] == "CASE_CHANGED_DURING_TURN"
    # The level that stands is the nurse's, and it says so.
    assert (history["final_esi"], history["review_display_status"], history["decision_type"]) == (
        3,
        "OVERRIDDEN",
        "ADJUST_ESI",
    )


@pytest.mark.asyncio
async def test_t15_a_danger_read_after_a_nurse_closed_the_case_reopens_nothing(client, runtime, maker, monkeypatch) -> None:
    """The second reading (ADR-0004) finds danger on a case that was closed while it read: act now, no new flag."""
    monkeypatch.setattr(routes_simple_triage, "_turn_locks", _AnotherWorker())
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy mệt"})
    session_id = opened.json()["session_id"]

    async def meanwhile() -> None:
        runtime.reading = DangerReading(NOTHING_SEEN)
        flagged = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "tôi vừa ngất xỉu"})
        assert flagged.json()["decision"]["status_v2"] == "ALERT"
        await _nurse_closes(client, session_id, final_esi=3)
        runtime.reading = DangerReading(
            SIGN_FOUND, EmergencySignal("SA_READER_SHOCK_V1", "EMERGENCY", "tái nhợt, lả người", "lả cả người đi")
        )

    runtime.during_reading = meanwhile
    answered = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "lả cả người đi rồi"})

    assert answered.status_code == 200 and "115" in answered.json()["message"]
    assert "tin nhắn mới không được chuyển cho nhân viên y tế" in answered.json()["message"]
    assert answered.json()["decision"]["handoff_confirmed"] is False
    assert (await _case(maker, session_id)).attention_rule_id == "SA_SCREEN_SYNCOPE_V1"
    assert (await _events(maker, session_id))[-1] == "DECISION_RECORDED"
    history = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert [row["turn_index"] for row in history["messages"]] == [0, 0, 1, 1, 2, 2]


@pytest.mark.asyncio
async def test_t15_a_case_unchanged_during_the_turn_concludes_as_usual(client, runtime, maker) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json={"message": "tôi thấy khó thở"})
    session_id = opened.json()["session_id"]

    async def nothing_happens() -> None:
        return None

    runtime.during_turn = nothing_happens
    runtime.exported = _breathless_session()
    runtime.next_result = _turn("RETURN_MATCH", [2])
    answered = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "thở 26 lần, SpO2 92"})

    assert answered.json()["decision"]["matched_esi_levels"] == [2]
    assert (await _case(maker, session_id)).ai_proposed_esi == 2
    assert "AI_PROPOSAL_RECORDED" in await _events(maker, session_id)
