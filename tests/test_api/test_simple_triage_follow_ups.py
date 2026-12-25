"""Follow-up check-ins after the nurse closed a simple_agent case.

Contract (src/simple_agent/follow_ups.py):

- only a case the nurse has closed takes a check-in, for 14 days;
- the note is screened by the deterministic emergency screen; a hit beats
  whatever the patient ticked and returns the fixed 115 guidance;
- worse symptoms route to a new triage session, never to a changed ESI;
- a retried submission never records a second check-in;
- the nurse sees every check-in on the case, flagged ones marked.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

import src.api.routes_nurse_simple as routes_nurse_simple
import src.api.routes_simple_triage as routes_simple_triage
from src.api.dependencies import get_current_nurse, get_current_patient
from src.main import app
from src.models.db_models import (
    SimpleAgentCaseEvent,
    SimpleAgentChatSession,
    SimpleAgentFollowUp,
    SimpleAgentNurseReview,
    User,
    get_utc_now,
)
from src.services.db import POSTGRES_ONLY_TABLES, get_async_session
from src.simple_agent.danger_reader import NOTHING_SEEN, DangerReading
from src.simple_agent.realtime import SIMPLE_STAFF_QUEUE_TOPIC, get_event_bus
from src.simple_agent.session import Session

PATIENT = User(id="patient-1", email="patient@test.local", full_name="Người bệnh", role="PATIENT")
OTHER_PATIENT = User(id="patient-2", email="other@test.local", full_name="Người khác", role="PATIENT")
NURSE = User(id="nurse-1", email="nurse1@test.local", full_name="Điều dưỡng Một", role="CLINICAL_NURSE")


class FakeRuntime:
    """Every turn returns a completed ESI 3 match; the corpus is never read."""

    corpus = None
    corpus_release = None

    async def process_turn(self, session_id: str, message: str, restore: Session | None = None) -> dict[str, Any]:
        return {
            "message": "Kết quả sàng lọc đã sẵn sàng.",
            "decision": {
                "route": "TRIAGE",
                "action": "RETURN_MATCH",
                "matched_esi_levels": [3],
                "concepts": [],
                "matched_atoms": [],
            },
        }

    async def read_danger(self, message: str, *, question: str | None = None) -> DangerReading:
        return DangerReading(NOTHING_SEEN)

    def export_session(self, session_id: str) -> Session:
        return Session()

    def has_hot_session(self, session_id: str) -> bool:
        return True

    def discard_session(self, session_id: str) -> None:
        return None


@pytest_asyncio.fixture
async def maker(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'follow_ups.db'}", connect_args={"timeout": 15})
    tables = [table for table in SQLModel.metadata.sorted_tables if table.name not in POSTGRES_ONLY_TABLES]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: SQLModel.metadata.create_all(sync_conn, tables=tables))
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        for user in (PATIENT, OTHER_PATIENT, NURSE):
            session.add(User(id=user.id, email=user.email, full_name=user.full_name, role=user.role))
        await session.commit()
    yield session_maker
    await engine.dispose()


@pytest.fixture(autouse=True)
def runtime(monkeypatch: pytest.MonkeyPatch) -> FakeRuntime:
    fake = FakeRuntime()
    settings = SimpleNamespace(simple_agent_enabled=True, simple_agent_unacknowledged_alert_minutes=5)
    monkeypatch.setattr(routes_simple_triage, "get_simple_agent_runtime", lambda: fake)
    monkeypatch.setattr(routes_nurse_simple, "get_simple_agent_runtime", lambda: fake)
    monkeypatch.setattr(routes_simple_triage, "get_settings", lambda: settings)
    monkeypatch.setattr(routes_nurse_simple, "get_settings", lambda: settings)
    # The decision record and the SBAR need a real corpus; these tests are
    # about follow-ups only, so the ESI 3 conclusion is taken as given.
    monkeypatch.setattr(routes_simple_triage, "_conclude", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(routes_simple_triage, "render_handoff", lambda **_: None)
    monkeypatch.setattr(routes_nurse_simple, "render_handoff", lambda **_: None)
    return fake


@pytest_asyncio.fixture
async def client(maker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncClient]:
    async def _session_override() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    async def _patient(request: Request) -> User:
        return OTHER_PATIENT if request.headers.get("x-test-patient") == "patient-2" else PATIENT

    async def _nurse() -> User:
        return NURSE

    app.dependency_overrides[get_async_session] = _session_override
    app.dependency_overrides[get_current_patient] = _patient
    app.dependency_overrides[get_current_nurse] = _nurse
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


async def _completed_case(client: AsyncClient, key: str) -> str:
    response = await client.post(
        "/api/v1/simple-triage/start", json={"message": "đau lưng âm ỉ hai hôm nay", "client_message_id": key}
    )
    assert response.status_code == 200
    return response.json()["session_id"]


async def _closed_case(client: AsyncClient, key: str) -> str:
    session_id = await _completed_case(client, key)
    claim = await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 0, "action": "CLAIM"})
    assert claim.status_code == 200
    decision = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/decision",
        json={"version": 1, "decision_type": "CONFIRM_ESI", "final_esi": 3, "reason_code": "MATCHES_PROTOCOL"},
    )
    assert decision.status_code == 200
    return session_id


def _url(session_id: str) -> str:
    return f"/api/v1/simple-triage/sessions/{session_id}/follow-ups"


@pytest.mark.asyncio
async def test_an_alert_closed_by_staff_accepts_a_flagged_check_in_without_an_ai_conclusion(client) -> None:
    start = await client.post("/api/v1/simple-triage/start", json={"message": "Tôi vừa ngất xỉu."})
    sid = start.json()["session_id"]
    assert start.json()["decision"]["status_v2"] == "ALERT"
    payload = {"status": "BETTER", "note": "Bây giờ tôi khó thở dữ dội.", "client_message_id": "fu-held-001"}
    assert (await client.post(_url(sid), json=payload)).status_code == 409
    path = f"/api/v1/nurse-simple/cases/{sid}"
    claim = await client.post(path + "/claim", json={"version": 0, "action": "CLAIM"})
    decision = await client.post(path + "/decision", json={
        "version": claim.json()["case_version"], "decision_type": "ADJUST_ESI", "final_esi": 2,
        "reason_code": "OTHER", "note": "Ca kiểm thử bàn giao.",
    })
    assert decision.status_code == 200
    assert (await client.get(_url(sid))).json()["open"] is True
    saved = await client.post(_url(sid), json=payload)
    assert saved.status_code == 201
    assert saved.json()["next_step"] == "EMERGENCY"
    assert "115" in saved.json()["safety_message"]
    assert (await client.post(_url(sid), json=payload)).json()["replayed"] is True
    state = (await client.get(f"/api/v1/simple-triage/sessions/{sid}")).json()
    assert (state["review_status"], state["final_esi"], state["follow_up_count"]) == ("HANDED_OFF", 2, 1)


async def _follow_up_rows(maker: async_sessionmaker[AsyncSession], session_id: str) -> list[SimpleAgentFollowUp]:
    async with maker() as session:
        return list(
            (await session.exec(select(SimpleAgentFollowUp).where(SimpleAgentFollowUp.session_id == session_id))).all()
        )


@pytest.mark.asyncio
async def test_a_case_still_waiting_for_the_nurse_takes_no_follow_up(client) -> None:
    session_id = await _completed_case(client, "fu-waiting-0001")

    response = await client.post(_url(session_id), json={"status": "BETTER"})

    assert response.status_code == 409
    assert "điều dưỡng đã chốt" in response.json()["detail"]
    summary = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert summary["follow_up_open"] is False


@pytest.mark.asyncio
async def test_a_check_in_is_recorded_without_touching_the_nurse_decision(client, maker) -> None:
    session_id = await _closed_case(client, "fu-better-0001")

    response = await client.post(
        _url(session_id), json={"status": "BETTER", "note": "  đã đỡ đau nhiều  ", "client_message_id": "fu-better-a1"}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["next_step"] == "CONTINUE_PLAN"
    assert body["safety_alert"] is None
    assert body["follow_up"]["note"] == "đã đỡ đau nhiều"
    assert body["follow_up"]["flagged"] is False

    summary = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert summary["follow_up_count"] == 1
    assert summary["last_follow_up_status"] == "BETTER"
    assert summary["follow_up_open"] is True
    assert summary["final_esi"] == 3
    assert summary["review_status"] == "HANDED_OFF"

    async with maker() as session:
        events = (
            await session.exec(
                select(SimpleAgentCaseEvent.event_type)
                .where(SimpleAgentCaseEvent.session_id == session_id)
                .order_by(SimpleAgentCaseEvent.id)
            )
        ).all()
    assert events[-1] == "FOLLOW_UP_RECORDED"


@pytest.mark.asyncio
async def test_worse_without_danger_signs_routes_to_a_new_triage(client) -> None:
    session_id = await _closed_case(client, "fu-worse-0001")

    response = await client.post(_url(session_id), json={"status": "WORSE", "note": "lưng đau nhiều hơn hôm qua"})

    assert response.status_code == 201
    assert response.json()["next_step"] == "RETRIAGE"
    assert response.json()["safety_message"] is None


@pytest.mark.asyncio
async def test_a_danger_sign_in_the_note_wins_over_the_ticked_status(client) -> None:
    session_id = await _closed_case(client, "fu-flag-0001")

    async with get_event_bus().subscribe([SIMPLE_STAFF_QUEUE_TOPIC]) as staff_feed:
        response = await client.post(
            _url(session_id), json={"status": "BETTER", "note": "đỡ đau lưng nhưng tối nay mẹ tôi co giật"}
        )
        announced = [staff_feed.get_nowait() for _ in range(staff_feed.qsize())]

    assert response.status_code == 201
    body = response.json()
    assert body["next_step"] == "EMERGENCY"
    assert body["safety_alert"]["rule_id"] == "SA_SCREEN_SEIZURE_V1"
    assert "115" in body["safety_message"]
    assert body["follow_up"]["flagged"] is True
    assert any("follow_up_flagged" in str(message) for message in announced)

    detail = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()
    assert detail["follow_ups"][0]["flagged"] is True
    # The nurse sees the same window the patient was given.
    assert detail["follow_up_window_days"] == 14
    assert detail["follow_up_closes_at"].endswith("Z")
    assert detail["final_esi"] == 3


@pytest.mark.asyncio
async def test_retrying_a_check_in_records_it_once(client, maker) -> None:
    session_id = await _closed_case(client, "fu-retry-0001")
    body = {"status": "SAME", "client_message_id": "fu-retry-a1"}

    first = await client.post(_url(session_id), json=body)
    second = await client.post(_url(session_id), json=body)

    assert first.status_code == second.status_code == 201
    assert second.json()["replayed"] is True
    assert second.json()["follow_up"]["id"] == first.json()["follow_up"]["id"]
    assert len(await _follow_up_rows(maker, session_id)) == 1


@pytest.mark.asyncio
async def test_where_the_patient_went_is_only_asked_when_they_sought_care(client) -> None:
    session_id = await _closed_case(client, "fu-setting-0001")

    wrong = await client.post(_url(session_id), json={"status": "SAME", "care_setting": "CLINIC"})
    right = await client.post(_url(session_id), json={"status": "SOUGHT_CARE", "care_setting": "EMERGENCY"})

    assert wrong.status_code == 422
    assert right.status_code == 201
    assert right.json()["follow_up"]["care_setting"] == "EMERGENCY"
    assert right.json()["next_step"] == "CONTINUE_PLAN"


@pytest.mark.asyncio
async def test_the_window_closes_fourteen_days_after_the_decision(client, maker) -> None:
    session_id = await _closed_case(client, "fu-window-0001")
    long_ago = get_utc_now() - timedelta(days=15)
    async with maker() as session:
        await session.execute(
            update(SimpleAgentNurseReview)
            .where(SimpleAgentNurseReview.session_id == session_id)
            .values(decided_at=long_ago, handed_off_at=long_ago)
        )
        await session.commit()

    response = await client.post(_url(session_id), json={"status": "SAME"})
    listing = (await client.get(_url(session_id))).json()

    assert response.status_code == 409
    assert "14 ngày" in response.json()["detail"]
    assert listing["open"] is False


@pytest.mark.asyncio
async def test_another_patients_case_is_not_found(client, maker) -> None:
    session_id = await _closed_case(client, "fu-owner-0001")

    response = await client.post(_url(session_id), json={"status": "SAME"}, headers={"x-test-patient": "patient-2"})
    listing = await client.get(_url(session_id), headers={"x-test-patient": "patient-2"})

    assert response.status_code == 404
    assert listing.status_code == 404
    assert await _follow_up_rows(maker, session_id) == []


@pytest.mark.asyncio
async def test_the_listing_is_newest_first_and_the_case_stays_closed(client, maker) -> None:
    session_id = await _closed_case(client, "fu-list-0001")
    await client.post(_url(session_id), json={"status": "SAME", "client_message_id": "fu-list-a1"})
    await client.post(_url(session_id), json={"status": "BETTER", "client_message_id": "fu-list-a2"})

    listing = (await client.get(_url(session_id))).json()

    assert [item["status"] for item in listing["follow_ups"]] == ["BETTER", "SAME"]
    assert listing["window_days"] == 14
    async with maker() as session:
        chat = (
            await session.exec(select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == session_id))
        ).one()
    assert chat.status == "COMPLETED"
