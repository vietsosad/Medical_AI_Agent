"""Phase-1 acceptance tests of the roadmap (docs/MEDTRIAGE_PRODUCT_ROADMAP.md §4).

- a flagged opening is committed and announced without calling the model, so
  a hung or failed model cannot delay the 115 reply or the queue entry
  (ADR-0002); later messages on the case are recorded for staff;
- a retried message (same client_message_id) never creates a second case/turn;
- of two nurses acting on the same case version, exactly one succeeds;
- queue reads never write; filtering/sorting/paging happen in SQL;
- the alert acknowledgement and the "nobody on shift" escalation;
- every change leaves an ordered, replayable case event;
- every proposal is stamped with the corpus release it was made against.

Each request gets its own database session (unlike the older emergency-flow
tests), so concurrent requests really are concurrent.
"""

from __future__ import annotations

import asyncio
import sqlite3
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
from src.agents.simple_agent_runtime import SimpleAgentTurnTimeoutError
from src.api.dependencies import get_current_nurse, get_current_patient
from src.main import app
from src.models.db_models import (
    SimpleAgentCaseEvent,
    SimpleAgentChatMessage,
    SimpleAgentChatSession,
    SimpleAgentNurseReview,
    User,
    get_utc_now,
)
from src.services.db import POSTGRES_ONLY_TABLES, get_async_session
from src.simple_agent.danger_reader import NOTHING_SEEN, DangerReading
from src.simple_agent.realtime import SIMPLE_STAFF_QUEUE_TOPIC, get_event_bus
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

PATIENT = User(id="patient-1", email="patient@test.local", full_name="Người bệnh", role="PATIENT")
NURSES = {
    "nurse-1": User(id="nurse-1", email="nurse1@test.local", full_name="Điều dưỡng Một", role="CLINICAL_NURSE"),
    "nurse-2": User(id="nurse-2", email="nurse2@test.local", full_name="Điều dưỡng Hai", role="CLINICAL_NURSE"),
}


def _turn(action: str = "ASK_NEXT", levels: list[int] | None = None) -> dict[str, Any]:
    return {
        "message": "Bạn bị như vậy từ khi nào?",
        "decision": {
            "route": "TRIAGE",
            "action": action,
            "matched_esi_levels": levels or [],
            "concepts": [],
            "matched_atoms": [],
        },
    }


class FakeRuntime:
    def __init__(self) -> None:
        self.corpus = load_corpus_from_sql_bundle()
        self.next_result: dict[str, Any] = _turn()
        self.results: list[dict[str, Any]] = []
        self.error: BaseException | None = None
        self.calls = 0
        self.delay = 0.0
        self.on_turn: Any = None
        self.discarded: list[str] = []

    @property
    def corpus_release(self) -> Any:
        return self.corpus.release

    async def process_turn(self, session_id: str, message: str, restore: Session | None = None) -> dict[str, Any]:
        self.calls += 1
        if self.on_turn is not None:
            self.on_turn(session_id)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        result = self.results.pop(0) if self.results else self.next_result
        return {"message": result["message"], "decision": dict(result["decision"])}

    async def read_danger(self, message: str, *, question: str | None = None) -> DangerReading:
        return DangerReading(NOTHING_SEEN)

    def export_session(self, session_id: str) -> Session:
        return Session()

    def has_hot_session(self, session_id: str) -> bool:
        return True

    def discard_session(self, session_id: str) -> None:
        self.discarded.append(session_id)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "reliability.db"


@pytest_asyncio.fixture
async def maker(db_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", connect_args={"timeout": 15})
    tables = [table for table in SQLModel.metadata.sorted_tables if table.name not in POSTGRES_ONLY_TABLES]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: SQLModel.metadata.create_all(sync_conn, tables=tables))
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        for user in (PATIENT, *NURSES.values()):
            session.add(User(id=user.id, email=user.email, full_name=user.full_name, role=user.role))
        await session.commit()
    yield session_maker
    await engine.dispose()


@pytest.fixture
def levels_taken_as_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the proof check, for tests about the queue's SQL and the release stamp.

    The fake runtime proposes levels its empty case cannot prove; the check
    would withhold them (see test_simple_triage_p0_regressions and
    tests/test_simple_agent_proof.py, where it is under test).
    """
    monkeypatch.setattr(routes_simple_triage, "_conclude", lambda *_args, **_kwargs: None)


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

    async def _nurse(request: Request) -> User:
        return NURSES[request.headers.get("x-test-nurse", "nurse-1")]

    app.dependency_overrides[get_async_session] = _session_override
    app.dependency_overrides[get_current_patient] = _patient
    app.dependency_overrides[get_current_nurse] = _nurse
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


async def _rows(maker: async_sessionmaker[AsyncSession], model: Any) -> list[Any]:
    async with maker() as session:
        return list((await session.exec(select(model))).all())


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


def _start(message: str, client_message_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"message": message}
    if client_message_id:
        body["client_message_id"] = client_message_id
    return body


async def _acknowledge(client: AsyncClient, session_id: str, *, nurse: str = "nurse-1") -> Any:
    """Acknowledge the alert on the nurse's screen, as the nurse UI does: by its id (plan §4.2)."""
    alert_id = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["alert_id"]
    return await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/acknowledge-alert",
        json={"alert_id": alert_id},
        headers={"x-test-nurse": nurse},
    )


async def _payloads(maker: async_sessionmaker[AsyncSession], session_id: str, event_type: str) -> list[dict[str, Any]]:
    async with maker() as session:
        rows = (
            await session.exec(
                select(SimpleAgentCaseEvent)
                .where(SimpleAgentCaseEvent.session_id == session_id, SimpleAgentCaseEvent.event_type == event_type)
                .order_by(SimpleAgentCaseEvent.id)
            )
        ).all()
    return [dict(row.payload or {}) for row in rows]


async def _chat_row(maker: async_sessionmaker[AsyncSession], session_id: str) -> SimpleAgentChatSession:
    async with maker() as session:
        return (
            await session.exec(select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == session_id))
        ).one()


async def _age_alert(maker: async_sessionmaker[AsyncSession], session_id: str, minutes: int) -> None:
    """Move the alert and every review moment back by ``minutes``, keeping their order."""
    delta = timedelta(minutes=minutes)
    async with maker() as session:
        chat = (
            await session.exec(select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == session_id))
        ).one()
        assert chat.attention_raised_at is not None
        chat.attention_raised_at -= delta
        session.add(chat)
        review = (
            await session.exec(select(SimpleAgentNurseReview).where(SimpleAgentNurseReview.session_id == session_id))
        ).first()
        if review is not None:
            for field in ("claimed_at", "alert_acknowledged_at", "decided_at"):
                moment = getattr(review, field)
                if moment is not None:
                    setattr(review, field, moment - delta)
            session.add(review)
        await session.commit()


# -- P0: the alert never waits for the model ----------------------------------


@pytest.mark.asyncio
async def test_a_flagged_opening_is_committed_and_announced_without_the_model(client, runtime, db_path) -> None:
    async with get_event_bus().subscribe([SIMPLE_STAFF_QUEUE_TOPIC]) as staff_feed:
        response = await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "open-no-model"))
        announced = staff_feed.qsize()

    assert response.status_code == 200
    session_id = response.json()["session_id"]
    # A separate connection sees only what is COMMITTED: all of it, at once.
    with sqlite3.connect(db_path) as raw:
        case = raw.execute(
            "SELECT attention_required, turn_count FROM simple_agent_chat_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        review = raw.execute(
            "SELECT review_status FROM simple_agent_nurse_reviews WHERE session_id = ?", (session_id,)
        ).fetchone()
        senders = raw.execute(
            "SELECT sender FROM simple_agent_chat_messages WHERE session_id = ? ORDER BY turn_index, created_at",
            (session_id,),
        ).fetchall()
        events = raw.execute(
            "SELECT event_type FROM simple_agent_case_events WHERE session_id = ?", (session_id,)
        ).fetchall()
    assert case == (1, 1)
    assert review == ("WAITING_REVIEW",)
    assert senders == [("PATIENT",), ("AGENT",)]
    assert events == [("CASE_FLAGGED",)]
    assert announced >= 1
    assert runtime.calls == 0


@pytest.mark.asyncio
async def test_a_hung_model_cannot_delay_a_flagged_opening(client, runtime, maker) -> None:
    runtime.delay = 30.0
    runtime.error = SimpleAgentTurnTimeoutError("turn exceeded 60s")

    response = await asyncio.wait_for(
        client.post("/api/v1/simple-triage/start", json=_start("mẹ tôi co giật", "open-timeout-0001")), timeout=5
    )

    assert response.status_code == 200
    body = response.json()
    assert (await _stored_decisions(maker, body["session_id"]))[0]["reason"] == "EMERGENCY_SCREEN_ALERT"
    assert body["decision"]["safety_alert"]["rule_id"] == "SA_SCREEN_SEIZURE_V1"
    assert await _events(maker, body["session_id"]) == ["CASE_FLAGGED"]
    assert runtime.calls == 0


@pytest.mark.asyncio
async def test_later_messages_on_a_flagged_case_are_recorded_for_staff(client, runtime, maker) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "open-then-continue"))
    session_id = opened.json()["session_id"]

    later = {"message": "cháu 5 tuổi", "client_message_id": "turn-1-age"}
    held = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json=later)
    retried = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json=later)

    assert held.status_code == retried.status_code == 200
    assert (await _stored_decisions(maker, session_id))[-1]["reason"] == "INTERVIEW_HELD_FOR_STAFF"
    assert "đã được ghi lại cho nhân viên y tế" in held.json()["message"]
    assert retried.json()["replayed"] is True and retried.json()["message"] == held.json()["message"]
    detail = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert detail["turn_count"] == 2
    assert [m["turn_index"] for m in detail["messages"]] == [0, 0, 1, 1]
    assert runtime.calls == 0


# -- P0: a retry is never a second case or a second turn ------------------------


@pytest.mark.asyncio
async def test_retrying_an_unflagged_opening_returns_the_same_case(client, runtime, maker) -> None:
    first = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau họng", "open-sore-throat"))
    retry = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau họng", "open-sore-throat"))

    assert first.status_code == retry.status_code == 200
    assert retry.json()["session_id"] == first.json()["session_id"]
    assert retry.json()["message"] == first.json()["message"]
    assert runtime.calls == 1
    assert len(await _rows(maker, SimpleAgentChatSession)) == 1


@pytest.mark.asyncio
async def test_concurrent_duplicate_openings_create_one_case(client, runtime, maker) -> None:
    runtime.delay = 0.05
    body = _start("tôi bị đau họng", "open-concurrent-1")

    responses = await asyncio.gather(*(client.post("/api/v1/simple-triage/start", json=body) for _ in range(3)))

    assert {response.status_code for response in responses} == {200}
    assert len({response.json()["session_id"] for response in responses}) == 1
    assert runtime.calls == 1
    assert len(await _rows(maker, SimpleAgentChatSession)) == 1


@pytest.mark.asyncio
async def test_a_failed_unflagged_opening_is_safe_to_retry(client, runtime, maker) -> None:
    runtime.error = RuntimeError("provider down")
    failed = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau họng", "open-retry-after-outage"))
    assert failed.status_code == 502
    assert await _rows(maker, SimpleAgentChatSession) == []

    runtime.error = None
    recovered = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau họng", "open-retry-after-outage"))
    again = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau họng", "open-retry-after-outage"))

    assert recovered.status_code == again.status_code == 200
    assert again.json()["session_id"] == recovered.json()["session_id"]
    assert len(await _rows(maker, SimpleAgentChatSession)) == 1


@pytest.mark.asyncio
async def test_retrying_a_chat_turn_does_not_run_or_record_it_twice(client, runtime, maker) -> None:
    opened = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau bụng", "open-abdominal-1"))
    session_id = opened.json()["session_id"]
    turn = {"message": "đau từ sáng nay", "client_message_id": "turn-1-onset"}

    first = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json=turn)
    retry = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json=turn)

    assert first.status_code == retry.status_code == 200
    assert retry.json().get("replayed") is True
    assert runtime.calls == 2  # opening + one real turn
    patient_rows = [row for row in await _rows(maker, SimpleAgentChatMessage) if row.sender == "PATIENT"]
    assert [row.turn_index for row in patient_rows].count(1) == 1
    chats = await _rows(maker, SimpleAgentChatSession)
    assert chats[0].turn_count == 2


@pytest.mark.asyncio
async def test_a_blank_message_is_rejected_before_any_model_call(client, runtime) -> None:
    response = await client.post("/api/v1/simple-triage/start", json={"message": "   "})

    assert response.status_code == 422
    assert runtime.calls == 0


# -- review rows, read-only queue, SQL paging ------------------------------------


@pytest.mark.asyncio
async def test_the_review_row_is_created_with_the_case_and_queue_reads_never_write(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [3])
    completed = await client.post("/api/v1/simple-triage/start", json=_start("tôi bị đau lưng", "open-backpain"))
    flagged = await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "open-flagged-2"))

    reviews = {row.session_id for row in await _rows(maker, SimpleAgentNurseReview)}
    assert reviews == {completed.json()["session_id"], flagged.json()["session_id"]}

    events_before = len(await _rows(maker, SimpleAgentCaseEvent))
    for bucket in ("QUEUE", "PARKED", "DECIDED"):
        assert (await client.get("/api/v1/nurse-simple/queue", params={"bucket": bucket})).status_code == 200
    assert (await client.get(f"/api/v1/nurse-simple/cases/{completed.json()['session_id']}")).status_code == 200
    assert len(await _rows(maker, SimpleAgentNurseReview)) == 2
    assert len(await _rows(maker, SimpleAgentCaseEvent)) == events_before


@pytest.mark.asyncio
async def test_a_legacy_case_without_a_review_row_reads_as_waiting(client, runtime, maker) -> None:
    async with maker() as session:
        session.add(
            SimpleAgentChatSession(
                session_id="legacy-1", patient_id=PATIENT.id, status="COMPLETED", initial_message="ho nhiều",
                matched_esi_levels=[4], ai_proposed_esi=4, completed_at=get_utc_now(),
            )
        )
        await session.commit()

    items = (await client.get("/api/v1/nurse-simple/queue")).json()["items"]

    assert [(item["session_id"], item["review_status"], item["case_version"]) for item in items] == [
        ("legacy-1", "WAITING_REVIEW", 0)
    ]
    assert await _rows(maker, SimpleAgentNurseReview) == []
    claimed = await client.post("/api/v1/nurse-simple/cases/legacy-1/claim", json={"version": 0, "action": "CLAIM"})
    assert claimed.status_code == 200 and claimed.json()["case_version"] == 1


@pytest.mark.asyncio
async def test_the_queue_sorts_filters_and_pages_in_sql(client, runtime, levels_taken_as_given) -> None:
    runtime.results = [_turn("RETURN_MATCH", [5]), _turn("RETURN_MATCH", [2, 4]), _turn("RETURN_MATCH", [3])]
    esi5 = (await client.post("/api/v1/simple-triage/start", json=_start("tôi bị ngứa", "q-esi5-0001"))).json()["session_id"]
    esi2 = (await client.post("/api/v1/simple-triage/start", json=_start("tôi khó thở", "q-esi2-0001"))).json()["session_id"]
    esi3 = (await client.post("/api/v1/simple-triage/start", json=_start("tôi đau lưng", "q-esi3-0001"))).json()["session_id"]
    runtime.next_result = _turn()
    flagged = (await client.post("/api/v1/simple-triage/start", json=_start("bố tôi bất tỉnh", "q-flag-0001"))).json()[
        "session_id"
    ]

    page1 = (await client.get("/api/v1/nurse-simple/queue", params={"page_size": 2})).json()
    page2 = (await client.get("/api/v1/nurse-simple/queue", params={"page_size": 2, "page": 2})).json()

    assert [item["session_id"] for item in page1["items"] + page2["items"]] == [flagged, esi2, esi3, esi5]
    assert page1["pagination"] == {"page": 1, "page_size": 2, "total_items": 4, "total_pages": 2}
    assert page1["summary"]["total_waiting"] == 4
    urgent = (await client.get("/api/v1/nurse-simple/queue", params={"esi_levels": "1,2"})).json()["items"]
    assert [item["session_id"] for item in urgent] == [flagged, esi2]
    searched = (await client.get("/api/v1/nurse-simple/queue", params={"q": "đau lưng"})).json()["items"]
    assert [item["session_id"] for item in searched] == [esi3]


# -- nurse concurrency -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stale_version_is_rejected_with_the_current_one(client, runtime) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [3])
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("đau lưng", "stale-1-0001"))).json()[
        "session_id"
    ]

    first = await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 0, "action": "CLAIM"})
    second = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/claim",
        json={"version": 0, "action": "CLAIM"},
        headers={"x-test-nurse": "nurse-2"},
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["detail"]["current_version"] == 1


@pytest.mark.asyncio
async def test_two_nurses_claiming_at_once_only_one_wins(client, runtime, maker) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [3])
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("đau lưng", "race-1-0001"))).json()[
        "session_id"
    ]

    responses = await asyncio.gather(
        *(
            client.post(
                f"/api/v1/nurse-simple/cases/{session_id}/claim",
                json={"version": 0, "action": "CLAIM"},
                headers={"x-test-nurse": nurse_id},
            )
            for nurse_id in ("nurse-1", "nurse-2")
        )
    )

    assert sorted(response.status_code for response in responses) == [200, 409]
    review = (await _rows(maker, SimpleAgentNurseReview))[0]
    assert review.version == 1
    assert (await _events(maker, session_id)).count("CASE_CLAIMED") == 1


@pytest.mark.asyncio
async def test_the_conditional_update_is_atomic_across_independent_sessions(runtime, maker) -> None:
    """Two sessions both read version 0; only one UPDATE ... WHERE version = 0 lands."""
    async with maker() as setup:
        setup.add(SimpleAgentChatSession(session_id="atomic-1", patient_id=PATIENT.id, status="COMPLETED"))
        await setup.flush()
        setup.add(SimpleAgentNurseReview(session_id="atomic-1"))
        await setup.commit()

    async with maker() as first, maker() as second:
        review_a = (await first.exec(select(SimpleAgentNurseReview))).one()
        review_b = (await second.exec(select(SimpleAgentNurseReview))).one()
        assert review_a.version == review_b.version == 0
        await routes_nurse_simple._transition_review(first, review_a, 0, {"review_status": "ASSIGNED"})
        await first.commit()
        with pytest.raises(Exception) as excinfo:
            await routes_nurse_simple._transition_review(second, review_b, 0, {"review_status": "PARKED"})
    assert getattr(excinfo.value, "status_code", None) == 409
    final = (await _rows(maker, SimpleAgentNurseReview))[0]
    assert (final.version, final.review_status) == (1, "ASSIGNED")


# -- alert acknowledgement and the "nobody on shift" path ------------------------


@pytest.mark.asyncio
async def test_acknowledging_an_alert_is_idempotent_and_visible_to_the_patient(client, runtime, maker) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "ack-1-0001"))).json()[
        "session_id"
    ]

    first = await _acknowledge(client, session_id)
    again = await _acknowledge(client, session_id, nurse="nurse-2")

    assert first.status_code == again.status_code == 200
    assert again.json()["alert_acknowledged_at"] == first.json()["alert_acknowledged_at"]
    assert again.json()["alert_acknowledged_by"] == "nurse-1"
    assert first.json()["case_version"] == 0  # acknowledging does not bump the claim version
    assert (await _events(maker, session_id)).count("ALERT_ACKNOWLEDGED") == 1
    patient_view = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert patient_view["attention_acknowledged_at"] is not None
    assert patient_view["escalation_due"] is False


@pytest.mark.asyncio
async def test_an_unacknowledged_flag_escalates_after_the_window(client, runtime, maker) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "esc-1-0001"))).json()[
        "session_id"
    ]
    fresh = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert fresh["escalation_due"] is False

    async with maker() as session:
        await session.execute(
            update(SimpleAgentChatSession)
            .where(SimpleAgentChatSession.session_id == session_id)
            .values(attention_raised_at=get_utc_now() - timedelta(minutes=10))
        )
        await session.commit()

    assert (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["escalation_due"] is True
    queue = (await client.get("/api/v1/nurse-simple/queue")).json()
    assert queue["items"][0]["alert_overdue"] is True
    assert queue["summary"]["alert_overdue_count"] == 1

    await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 0, "action": "CLAIM"})
    assert (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["escalation_due"] is False


@pytest.mark.asyncio
async def test_acknowledging_a_case_without_a_flag_is_refused(client, runtime) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [4])
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("ho khan", "noflag-1"))).json()[
        "session_id"
    ]

    response = await client.post(f"/api/v1/nurse-simple/cases/{session_id}/acknowledge-alert")

    assert response.status_code == 409


# -- one alert per signal (plan §4.2) ---------------------------------------------


@pytest.mark.asyncio
async def test_a_signal_after_the_alert_was_seen_opens_a_new_alert_nobody_has_acknowledged(
    client, runtime, maker
) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "again-1-0001"))).json()[
        "session_id"
    ]
    first_alert = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["alert_id"]
    assert (await _acknowledge(client, session_id)).status_code == 200

    again = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "cháu đang co giật"})

    assert again.status_code == 200
    assert again.json()["decision"]["safety_alert"]["rule_id"] == "SA_SCREEN_SEIZURE_V1"
    detail = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()
    # The acknowledgement of the fainting does not cover the seizure.
    assert detail["alert_id"] not in (None, first_alert)
    assert (detail["alert_acknowledged_at"], detail["alert_acknowledged_by"]) == (None, None)
    assert (await _chat_row(maker, session_id)).attention_rule_id == "SA_SCREEN_SEIZURE_V1"
    patient_view = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()
    assert patient_view["attention_acknowledged_at"] is None
    flagged = await _payloads(maker, session_id, "CASE_FLAGGED")
    assert [(event["opens_new_alert"], event["supersedes_alert_id"]) for event in flagged] == [
        (True, None),
        (True, first_alert),
    ]
    assert flagged[1]["alert_id"] == detail["alert_id"]
    # The reply on the held case no longer says the alert was seen.
    held = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "cháu vẫn vậy"})
    assert "đang chờ điều dưỡng trực tiếp nhận" in held.json()["message"]

    stale = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/acknowledge-alert", json={"alert_id": first_alert}
    )
    current = await _acknowledge(client, session_id)

    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "ALERT_SUPERSEDED"
    assert stale.json()["detail"]["current_alert_id"] == detail["alert_id"]
    assert current.status_code == 200
    assert current.json()["alert_id"] == detail["alert_id"]
    acknowledged = await _payloads(maker, session_id, "ALERT_ACKNOWLEDGED")
    assert [event["alert_id"] for event in acknowledged] == [first_alert, detail["alert_id"]]


@pytest.mark.asyncio
async def test_a_signal_nobody_has_seen_yet_joins_the_alert_and_keeps_its_clock(client, runtime, maker) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "join-1-0001"))).json()[
        "session_id"
    ]
    before = await _chat_row(maker, session_id)

    await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "cháu đang co giật"})

    after = await _chat_row(maker, session_id)
    # The overdue clock and the reason stay those of the first, unseen signal ...
    assert after.attention_raised_at == before.attention_raised_at
    assert after.attention_rule_id == before.attention_rule_id == "SA_SCREEN_SYNCOPE_V1"
    # ... but the id moves, so a screen still showing the first cannot acknowledge the second.
    assert after.attention_alert_id not in (None, before.attention_alert_id)
    flagged = await _payloads(maker, session_id, "CASE_FLAGGED")
    assert [(event["opens_new_alert"], event["rule_id"]) for event in flagged] == [
        (True, "SA_SCREEN_SYNCOPE_V1"),
        (False, "SA_SCREEN_SEIZURE_V1"),
    ]
    assert flagged[1]["supersedes_alert_id"] == before.attention_alert_id
    acknowledge = f"/api/v1/nurse-simple/cases/{session_id}/acknowledge-alert"
    assert (await client.post(acknowledge, json={"alert_id": before.attention_alert_id})).status_code == 409
    assert (await client.post(acknowledge)).status_code == 409
    assert await _payloads(maker, session_id, "ALERT_ACKNOWLEDGED") == []
    assert (await client.post(acknowledge, json={"alert_id": after.attention_alert_id})).status_code == 200


@pytest.mark.asyncio
async def test_a_claim_made_before_the_alert_is_not_taken_for_seeing_it(client, runtime, maker) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "claim-1-0001"))).json()[
        "session_id"
    ]
    claimed = await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 0, "action": "CLAIM"})
    assert claimed.status_code == 200

    await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "cháu đang co giật"})
    held = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "cháu vẫn vậy"})
    await _age_alert(maker, session_id, minutes=10)

    assert "chưa xác nhận đã thấy cảnh báo mới nhất" in held.json()["message"]
    mine = (await client.get("/api/v1/nurse-simple/queue", params={"mine_only": "true"})).json()
    assert mine["items"][0]["alert_overdue"] is True
    assert mine["summary"]["alert_overdue_count"] == 1
    assert (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["escalation_due"] is True

    assert (await _acknowledge(client, session_id)).status_code == 200

    mine = (await client.get("/api/v1/nurse-simple/queue", params={"mine_only": "true"})).json()
    assert mine["items"][0]["alert_overdue"] is False
    assert mine["summary"]["alert_overdue_count"] == 0
    assert (await client.get(f"/api/v1/simple-triage/sessions/{session_id}")).json()["escalation_due"] is False
    answered = await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "cháu đã đỡ hơn"})
    assert "Điều dưỡng đã nhận ca của bạn." in answered.json()["message"]


@pytest.mark.asyncio
async def test_a_flagged_message_to_staff_on_a_claimed_case_waits_for_its_own_acknowledgement(
    client, runtime, maker
) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [4])
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("ho khan", "staff-claim-1-0001"))).json()[
        "session_id"
    ]
    await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 0, "action": "CLAIM"})

    sent = await client.post(
        f"/api/v1/simple-triage/chat/{session_id}/message-to-staff",
        json={"content": "Con tôi đang co giật", "client_message_id": "staff-claim-1-msg"},
    )
    await _age_alert(maker, session_id, minutes=10)

    assert sent.status_code == 201
    detail = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()
    assert detail["alert_id"] is not None and detail["alert_acknowledged_at"] is None
    assert detail["alert_overdue"] is True
    assert (await _acknowledge(client, session_id)).status_code == 200
    assert (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["alert_overdue"] is False


@pytest.mark.asyncio
async def test_the_handoff_of_a_flagged_case_is_the_alert_handoff(client, runtime) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "handoff-1-0001"))).json()[
        "session_id"
    ]

    before = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["sbar"]
    await _acknowledge(client, session_id)
    after = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}")).json()["sbar"]

    # Plan §7.2 Mẫu A: an urgent handoff, no proposal, receipt stated truthfully.
    assert (before["kind"], before["proposed_esi"], before["citations"]) == ("ALERT_HANDOFF", None, [])
    assert "chưa có xác nhận tiếp nhận" in before["situation"]
    assert before["recommendation"].startswith("Đề nghị điều dưỡng trực xác nhận đã nhận cảnh báo ngay")
    assert "đã xác nhận thấy cảnh báo" in after["situation"]
    assert after["open_alert"]["seen_at"] is not None


@pytest.mark.asyncio
async def test_a_flag_raised_before_alerts_had_ids_is_acknowledged_without_one(client, runtime, maker) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "legacy-flag-0001"))).json()[
        "session_id"
    ]
    async with maker() as session:
        await session.execute(
            update(SimpleAgentChatSession)
            .where(SimpleAgentChatSession.session_id == session_id)
            .values(attention_alert_id=None)
        )
        await session.commit()
    acknowledge = f"/api/v1/nurse-simple/cases/{session_id}/acknowledge-alert"

    assert (await client.post(acknowledge, json={"alert_id": "not-this-case"})).status_code == 409
    response = await client.post(acknowledge)

    assert response.status_code == 200
    assert response.json()["alert_id"] is None
    assert response.json()["alert_acknowledged_at"] is not None
    assert [event["alert_id"] for event in await _payloads(maker, session_id, "ALERT_ACKNOWLEDGED")] == [None]


# -- durable events ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_case_events_form_an_ordered_audit_trail_that_replays_by_cursor(client, runtime) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "audit-1-0001"))).json()[
        "session_id"
    ]
    await _acknowledge(client, session_id)
    await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 0, "action": "CLAIM"})
    decided = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/decision",
        json={
            "version": 1,
            "decision_type": "ADJUST_ESI",
            "final_esi": 2,
            "reason_code": "ADDITIONAL_CLINICAL_JUDGMENT",
            "note": "Ngất ở trẻ nhỏ, cần đánh giá ngay tại cơ sở.",
        },
    )
    assert decided.status_code == 200

    trail = (await client.get(f"/api/v1/nurse-simple/cases/{session_id}/events")).json()["events"]
    assert [event["event_type"] for event in trail] == [
        "CASE_FLAGGED",
        "ALERT_ACKNOWLEDGED",
        "CASE_CLAIMED",
        "DECISION_RECORDED",
    ]
    assert trail[-1]["actor_name"] == "Điều dưỡng Một"
    assert trail[-1]["payload"]["final_esi"] == 2

    replay = (await client.get("/api/v1/nurse-simple/events", params={"after_id": trail[1]["id"]})).json()
    assert [event["event_type"] for event in replay["events"]] == ["CASE_CLAIMED", "DECISION_RECORDED"]
    assert replay["last_id"] == trail[-1]["id"]


@pytest.mark.asyncio
async def test_the_patient_timeline_hides_staff_internal_moves(client, runtime) -> None:
    session_id = (await client.post("/api/v1/simple-triage/start", json=_start("con tôi ngất xỉu", "timeline-1"))).json()[
        "session_id"
    ]
    await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/claim",
        json={"version": 0, "action": "PARK", "reason": "Chờ gọi lại cho người nhà"},
    )
    await client.post(f"/api/v1/nurse-simple/cases/{session_id}/claim", json={"version": 1, "action": "RESTORE"})

    timeline = (await client.get(f"/api/v1/simple-triage/sessions/{session_id}/events")).json()["events"]

    assert [event["event_type"] for event in timeline] == ["CASE_FLAGGED"]
    assert set(timeline[0]) == {"id", "event_type", "created_at"}


# -- corpus provenance ------------------------------------------------------------


@pytest.mark.asyncio
async def test_every_proposal_is_stamped_with_the_corpus_release(
    client, runtime, maker, levels_taken_as_given
) -> None:
    runtime.next_result = _turn("RETURN_MATCH", [3])
    release = runtime.corpus.release

    response = await client.post("/api/v1/simple-triage/start", json=_start("tôi đau lưng", "stamp-1-0001"))

    # The stamp is part of the audit record; the patient's reply does not carry versions.
    assert "corpus_release" not in response.json()["decision"]
    stamp = (await _stored_decisions(maker, response.json()["session_id"]))[0]["corpus_release"]
    assert stamp == {"release_id": release.release_id, "checksum": release.checksum}
    chat = (await _rows(maker, SimpleAgentChatSession))[0]
    assert (chat.corpus_release_id, chat.corpus_checksum, chat.ai_proposed_esi) == (
        release.release_id,
        release.checksum,
        3,
    )
    detail = (await client.get(f"/api/v1/nurse-simple/cases/{chat.session_id}")).json()
    assert detail["corpus_release_id"] == release.release_id
