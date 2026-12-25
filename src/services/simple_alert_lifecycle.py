"""The life of each emergency alert on a pilot case (plan §4.2, ADR-0002).

The emergency screen flags a case for the nurse queue (``attention_required``).
A case used to carry one flag for life: a second signal after a nurse had
acknowledged the first was swallowed without a trace, and the old
acknowledgement was read as covering it. This module is the one place both
routers and the queue's SQL take their answer from: when a flagged message
opens a new alert, and when the current alert counts as seen by a human.

- Every flagged message gets a fresh ``attention_alert_id``. An acknowledgement
  must name the current id, so a screen still showing an older signal cannot
  acknowledge a newer one.
- The current alert is **seen** once an acknowledgement names it, or a nurse
  claims or decides the case *at or after* the moment it was raised. A claim
  made before the alert appeared says nothing about the new signal (plan T18:
  never invent a "received" state).
- A signal that arrives while the current alert is still unseen joins it: the
  id changes, but the raise time, reason and rule stay, so the overdue clock is
  not reset each time the patient writes again.
- A signal that arrives once the current alert has been seen opens a new alert,
  with its own raise time, reason and rule, which nobody has acknowledged yet.
- A closed case raises no alert (see ``routes_simple_triage``).
- A flag raised before migration 0005 has no id; an acknowledgement counts for
  it only when given at or after its raise time.

An acknowledgement racing a new signal is safe because it names an id. A claim
racing one can count it as seen; whoever claimed then opens the case and has
the message in front of them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_

from src.models.db_models import SimpleAgentChatSession, SimpleAgentNurseReview, utc_iso
from src.simple_agent.danger_reader import READER_RULE_PREFIX
from src.simple_agent.emergency_screen import EmergencySignal
from src.simple_agent.sbar import CaseAlert

_HANDED_OFF = "HANDED_OFF"


@dataclass(frozen=True)
class RecordedSignal:
    """What one flagged message did to the case's alert, for its ``CASE_FLAGGED`` event."""

    alert_id: str
    supersedes_alert_id: str | None
    alert_raised_at: datetime
    opens_new_alert: bool

    def event_payload(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "supersedes_alert_id": self.supersedes_alert_id,
            "alert_raised_at": utc_iso(self.alert_raised_at),
            "opens_new_alert": self.opens_new_alert,
        }


def acknowledged_at(chat: SimpleAgentChatSession, review: SimpleAgentNurseReview | None) -> datetime | None:
    """The acknowledgement of the case's current alert; ``None`` when the stored one named another alert."""
    if review is None or review.alert_acknowledged_at is None:
        return None
    if not chat.attention_required or chat.attention_raised_at is None:
        return None
    if chat.attention_alert_id is not None:
        return review.alert_acknowledged_at if review.acknowledged_alert_id == chat.attention_alert_id else None
    # A flag from before alerts had ids: only an acknowledgement given since it was raised counts.
    return review.alert_acknowledged_at if review.alert_acknowledged_at >= chat.attention_raised_at else None


def seen_at(chat: SimpleAgentChatSession, review: SimpleAgentNurseReview | None) -> datetime | None:
    """When a human first saw the current alert: its acknowledgement, or a claim or decision since it was raised."""
    raised = chat.attention_raised_at
    if not chat.attention_required or raised is None:
        return None
    moments = [acknowledged_at(chat, review)]
    if review is not None:
        moments += [
            moment
            for moment in (review.claimed_at, review.decided_at, review.handed_off_at)
            if moment is not None and moment >= raised
        ]
    return min((moment for moment in moments if moment is not None), default=None)


def case_alert(chat: SimpleAgentChatSession, review: SimpleAgentNurseReview | None) -> CaseAlert | None:
    """The case's current alert as the SBAR states it; ``None`` if the case was never flagged."""
    if not chat.attention_required or chat.attention_raised_at is None:
        return None
    return CaseAlert(
        label=chat.attention_reason or "dấu hiệu nguy kịch",
        raised_at=chat.attention_raised_at,
        seen_at=seen_at(chat, review),
        read_by_model=(chat.attention_rule_id or "").startswith(READER_RULE_PREFIX),
    )


def is_overdue(
    chat: SimpleAgentChatSession, review: SimpleAgentNurseReview | None, *, now: datetime, minutes: int
) -> bool:
    """Flagged, nobody has seen the current alert, and the window since it was raised has passed."""
    if not chat.attention_required or chat.attention_raised_at is None:
        return False
    if review is not None and review.review_status == _HANDED_OFF:
        return False
    if seen_at(chat, review) is not None:
        return False
    return now - chat.attention_raised_at >= timedelta(minutes=minutes)


def unseen_alert_clauses() -> tuple[Any, ...]:
    """SQL twin of "flagged, not closed, ``seen_at`` is None", so the queue counts overdue alerts in the database.

    Written for an outer join on the review row: a case nobody touched has
    NULL review columns, and every NULL reads as "not seen".
    """
    chat, review = SimpleAgentChatSession, SimpleAgentNurseReview
    raised = chat.attention_raised_at
    return (
        chat.attention_required.is_(True),
        raised.is_not(None),
        or_(
            review.alert_acknowledged_at.is_(None),
            and_(
                chat.attention_alert_id.is_not(None),
                or_(review.acknowledged_alert_id.is_(None), review.acknowledged_alert_id != chat.attention_alert_id),
            ),
            and_(chat.attention_alert_id.is_(None), review.alert_acknowledged_at < raised),
        ),
        or_(review.claimed_at.is_(None), review.claimed_at < raised),
        or_(review.decided_at.is_(None), review.decided_at < raised),
        or_(review.handed_off_at.is_(None), review.handed_off_at < raised),
        or_(review.review_status.is_(None), review.review_status != _HANDED_OFF),
    )


def record_signal(
    chat: SimpleAgentChatSession, signal: EmergencySignal, review: SimpleAgentNurseReview | None, *, now: datetime
) -> RecordedSignal:
    """Give a flagged message its alert id, opening a new alert unless the current one is still unseen."""
    previous = chat.attention_alert_id if chat.attention_required else None
    raised_at = chat.attention_raised_at
    opens_new_alert = not chat.attention_required or raised_at is None or seen_at(chat, review) is not None
    if opens_new_alert or raised_at is None:
        raised_at = now
        chat.attention_required = True
        chat.attention_reason = signal.label
        chat.attention_rule_id = signal.rule_id
        chat.attention_raised_at = now
    alert_id = uuid.uuid4().hex
    chat.attention_alert_id = alert_id
    return RecordedSignal(
        alert_id=alert_id,
        supersedes_alert_id=previous,
        alert_raised_at=raised_at,
        opens_new_alert=opens_new_alert,
    )
