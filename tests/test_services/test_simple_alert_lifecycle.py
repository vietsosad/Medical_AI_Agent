"""One alert per emergency signal (plan §4.2): when a signal opens a new alert, and when one counts as seen."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel, select

from src.models.db_models import SimpleAgentChatSession, SimpleAgentNurseReview, User
from src.services.simple_alert_lifecycle import (
    acknowledged_at,
    is_overdue,
    record_signal,
    seen_at,
    unseen_alert_clauses,
)
from src.simple_agent.emergency_screen import screen_patient_message

RAISED = datetime(2026, 12, 17, 8, 0, 0)
SYNCOPE = screen_patient_message("con tôi ngất xỉu")
SEIZURE = screen_patient_message("cháu đang co giật")


def _flagged(alert_id: str | None = "alert-a", *, session_id: str = "case-1") -> SimpleAgentChatSession:
    return SimpleAgentChatSession(
        session_id=session_id,
        patient_id="patient-1",
        attention_required=True,
        attention_reason="ngất",
        attention_rule_id="SA_SCREEN_SYNCOPE_V1",
        attention_raised_at=RAISED,
        attention_alert_id=alert_id,
    )


def _review(session_id: str = "case-1", **values: object) -> SimpleAgentNurseReview:
    return SimpleAgentNurseReview(session_id=session_id, **values)


def test_the_screen_gives_the_signals_these_tests_use() -> None:
    assert SYNCOPE is not None and SEIZURE is not None
    assert (SYNCOPE.rule_id, SEIZURE.rule_id) == ("SA_SCREEN_SYNCOPE_V1", "SA_SCREEN_SEIZURE_V1")


def test_the_first_signal_opens_an_alert() -> None:
    assert SYNCOPE is not None
    chat = SimpleAgentChatSession(session_id="case-1", patient_id="patient-1")

    recorded = record_signal(chat, SYNCOPE, None, now=RAISED)

    assert (recorded.opens_new_alert, recorded.supersedes_alert_id, recorded.alert_raised_at) == (True, None, RAISED)
    assert chat.attention_required and chat.attention_alert_id == recorded.alert_id
    assert (chat.attention_rule_id, chat.attention_raised_at) == ("SA_SCREEN_SYNCOPE_V1", RAISED)


def test_a_signal_on_an_unseen_alert_joins_it_without_resetting_its_clock() -> None:
    assert SEIZURE is not None
    chat = _flagged()

    recorded = record_signal(chat, SEIZURE, _review(), now=RAISED + timedelta(minutes=3))

    assert (recorded.opens_new_alert, recorded.supersedes_alert_id) == (False, "alert-a")
    assert recorded.alert_id not in ("alert-a", None) and chat.attention_alert_id == recorded.alert_id
    assert (chat.attention_rule_id, chat.attention_raised_at) == ("SA_SCREEN_SYNCOPE_V1", RAISED)


def test_a_signal_after_the_alert_was_acknowledged_opens_a_new_one() -> None:
    assert SEIZURE is not None
    chat = _flagged()
    review = _review(alert_acknowledged_at=RAISED + timedelta(minutes=1), acknowledged_alert_id="alert-a")
    later = RAISED + timedelta(minutes=30)

    recorded = record_signal(chat, SEIZURE, review, now=later)

    assert (recorded.opens_new_alert, recorded.supersedes_alert_id) == (True, "alert-a")
    assert (chat.attention_rule_id, chat.attention_raised_at) == ("SA_SCREEN_SEIZURE_V1", later)
    # The stored acknowledgement named the earlier alert: it covers nothing now.
    assert acknowledged_at(chat, review) is None and seen_at(chat, review) is None


def test_only_an_acknowledgement_naming_the_current_alert_counts() -> None:
    moment = RAISED + timedelta(minutes=2)

    assert acknowledged_at(_flagged(), _review(alert_acknowledged_at=moment, acknowledged_alert_id="alert-a")) == moment
    assert acknowledged_at(_flagged(), _review(alert_acknowledged_at=moment, acknowledged_alert_id="alert-0")) is None
    # Given before alerts had ids, it cannot name this one.
    assert acknowledged_at(_flagged(), _review(alert_acknowledged_at=moment)) is None


def test_a_flag_from_before_alert_ids_reads_its_acknowledgement_by_time() -> None:
    legacy = _flagged(alert_id=None)

    assert acknowledged_at(legacy, _review(alert_acknowledged_at=RAISED + timedelta(minutes=1))) is not None
    assert acknowledged_at(legacy, _review(alert_acknowledged_at=RAISED - timedelta(minutes=1))) is None


def test_a_claim_counts_as_seeing_the_alert_only_from_the_moment_it_was_raised() -> None:
    after = RAISED + timedelta(minutes=4)

    assert seen_at(_flagged(), _review(claimed_at=RAISED - timedelta(minutes=10))) is None
    assert seen_at(_flagged(), _review(claimed_at=after)) == after
    assert seen_at(_flagged(), _review(decided_at=after)) == after
    assert seen_at(SimpleAgentChatSession(session_id="calm", patient_id="patient-1"), _review(claimed_at=after)) is None


def test_the_earliest_way_of_seeing_the_alert_is_the_one_reported() -> None:
    review = _review(
        alert_acknowledged_at=RAISED + timedelta(minutes=5),
        acknowledged_alert_id="alert-a",
        claimed_at=RAISED + timedelta(minutes=2),
    )

    assert seen_at(_flagged(), review) == RAISED + timedelta(minutes=2)


@pytest.mark.parametrize(
    ("review", "minutes_later", "expected"),
    [
        (None, 4, False),
        (None, 5, True),
        (_review(claimed_at=RAISED - timedelta(minutes=10)), 30, True),
        (_review(alert_acknowledged_at=RAISED + timedelta(minutes=1), acknowledged_alert_id="alert-a"), 30, False),
        (_review(review_status="HANDED_OFF"), 30, False),
    ],
)
def test_an_alert_is_overdue_while_nobody_has_seen_it_past_the_window(
    review: SimpleAgentNurseReview | None, minutes_later: int, expected: bool
) -> None:
    now = RAISED + timedelta(minutes=minutes_later)

    assert is_overdue(_flagged(), review, now=now, minutes=5) is expected


def test_the_queue_sql_agrees_with_the_python_rule_on_every_kind_of_case() -> None:
    before, after = RAISED - timedelta(minutes=5), RAISED + timedelta(minutes=5)
    cases: dict[str, tuple[SimpleAgentChatSession, SimpleAgentNurseReview | None]] = {
        "calm": (SimpleAgentChatSession(session_id="calm", patient_id="patient-1"), None),
        "untouched": (_flagged(session_id="untouched"), None),
        "empty-review": (_flagged(session_id="empty-review"), _review("empty-review")),
        "acknowledged": (
            _flagged(session_id="acknowledged"),
            _review("acknowledged", alert_acknowledged_at=after, acknowledged_alert_id="alert-a"),
        ),
        "acknowledged-older": (
            _flagged("alert-b", session_id="acknowledged-older"),
            _review("acknowledged-older", alert_acknowledged_at=after, acknowledged_alert_id="alert-a"),
        ),
        "acknowledged-without-id": (
            _flagged(session_id="acknowledged-without-id"),
            _review("acknowledged-without-id", alert_acknowledged_at=after),
        ),
        "claimed-before": (_flagged(session_id="claimed-before"), _review("claimed-before", claimed_at=before)),
        "claimed-after": (_flagged(session_id="claimed-after"), _review("claimed-after", claimed_at=after)),
        "legacy-acknowledged": (
            _flagged(None, session_id="legacy-acknowledged"),
            _review("legacy-acknowledged", alert_acknowledged_at=after),
        ),
        "legacy-acknowledged-before": (
            _flagged(None, session_id="legacy-acknowledged-before"),
            _review("legacy-acknowledged-before", alert_acknowledged_at=before),
        ),
        "closed": (
            _flagged(session_id="closed"),
            _review("closed", review_status="HANDED_OFF", decided_at=after, handed_off_at=after),
        ),
        "decided-before": (_flagged(session_id="decided-before"), _review("decided-before", decided_at=before)),
    }
    expected = {
        session_id
        for session_id, (chat, review) in cases.items()
        if chat.attention_required
        and (review is None or review.review_status != "HANDED_OFF")
        and seen_at(chat, review) is None
    }
    engine = create_engine("sqlite://")
    tables = [User.__table__, SimpleAgentChatSession.__table__, SimpleAgentNurseReview.__table__]
    SQLModel.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        session.add(User(id="patient-1", email="p@test.local", full_name="P", role="PATIENT"))
        for chat, review in cases.values():
            session.add(chat)
            if review is not None:
                session.add(review)
        session.commit()
        unseen = set(
            session.exec(
                select(SimpleAgentChatSession.session_id)
                .outerjoin(
                    SimpleAgentNurseReview,
                    SimpleAgentNurseReview.session_id == SimpleAgentChatSession.session_id,
                )
                .where(*unseen_alert_clauses())
            ).all()
        )

    assert unseen == expected
    assert expected == {
        "untouched",
        "empty-review",
        "acknowledged-older",
        "acknowledged-without-id",
        "claimed-before",
        "legacy-acknowledged-before",
        "decided-before",
    }
