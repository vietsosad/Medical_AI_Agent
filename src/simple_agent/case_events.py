"""Durable case events for the simple_agent pilot (outbox + audit trail).

Pattern, everywhere a case changes:

1. ``record_case_event(db, ...)`` adds a ``SimpleAgentCaseEvent`` row to the
   *same* session/transaction as the change itself -- no commit here;
2. the caller commits once (change + event succeed or fail together);
3. ``announce_case_events(...)`` publishes "something changed" on the
   in-process bus, carrying the durable ``event_id``.

A lost bus message therefore only delays a screen; the event is still in
Postgres and any client can catch up with ``GET .../events?after_id=``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.db_models import SimpleAgentCaseEvent, utc_iso
from src.simple_agent.realtime import (
    EVENT_CASE_STATUS_CHANGED,
    SIMPLE_STAFF_QUEUE_TOPIC,
    get_event_bus,
    simple_case_topic,
    simple_patient_topic,
)

ActorType = Literal["PATIENT", "NURSE", "SYSTEM"]

# -- event vocabulary ---------------------------------------------------------
CASE_FLAGGED = "CASE_FLAGGED"
"""The deterministic emergency screen raised "cần xem ngay" (no ESI implied)."""
MODEL_FALLBACK_SERVED = "MODEL_FALLBACK_SERVED"
"""The model failed or timed out on a flagged turn; the fixed safety reply was served.

No longer written: since ADR-0002 a flagged turn never calls the model. Kept
so the timelines of older cases still read."""
AI_PROPOSAL_RECORDED = "AI_PROPOSAL_RECORDED"
"""The agent ended the interview with one proven ESI proposal (status PROPOSED)."""
INSUFFICIENT_EVIDENCE_RECORDED = "INSUFFICIENT_EVIDENCE_RECORDED"
"""The agent ended the interview without a proven criterion: no level (plan P0-06).

Kept apart from ``AI_PROPOSAL_RECORDED`` so nothing counts it as a proposal --
not the timeline, not the nurse's override rate. ``status_reasons`` says why."""
RESOURCE_COUNT_RECORDED = "RESOURCE_COUNT_RECORDED"
"""Staff entered the resource count of a finished case, and the same criteria decided again.

The payload has the count, the level before and after, and the version of the
decision record written with it. Staff-internal: the patient reads the
nurse's decision, not the steps to it."""
ALERT_ACKNOWLEDGED = "ALERT_ACKNOWLEDGED"
CASE_CLAIMED = "CASE_CLAIMED"
CASE_RELEASED = "CASE_RELEASED"
CASE_PARKED = "CASE_PARKED"
CASE_RESTORED = "CASE_RESTORED"
DECISION_RECORDED = "DECISION_RECORDED"
FOLLOW_UP_RECORDED = "FOLLOW_UP_RECORDED"
"""The patient checked in after the case was closed (better/same/worse/sought care).

Never changes the nurse's ESI or the review status; ``follow_up_flagged`` says
whether the note hit the deterministic emergency screen."""

KNOWN_CASE_EVENTS = frozenset(
    {
        CASE_FLAGGED,
        MODEL_FALLBACK_SERVED,
        AI_PROPOSAL_RECORDED,
        INSUFFICIENT_EVIDENCE_RECORDED,
        RESOURCE_COUNT_RECORDED,
        ALERT_ACKNOWLEDGED,
        CASE_CLAIMED,
        CASE_RELEASED,
        CASE_PARKED,
        CASE_RESTORED,
        DECISION_RECORDED,
        FOLLOW_UP_RECORDED,
    }
)

#: Events a patient may see in their own case timeline. Staff-internal moves
#: (park/restore/release) stay off the patient side.
PATIENT_VISIBLE_EVENTS = frozenset(
    {
        CASE_FLAGGED,
        MODEL_FALLBACK_SERVED,
        AI_PROPOSAL_RECORDED,
        INSUFFICIENT_EVIDENCE_RECORDED,
        ALERT_ACKNOWLEDGED,
        CASE_CLAIMED,
        DECISION_RECORDED,
    }
)


def record_case_event(
    db: AsyncSession,
    *,
    session_id: str,
    event_type: str,
    actor_type: ActorType,
    actor_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> SimpleAgentCaseEvent:
    """Stage an event in the caller's transaction. Never commits."""
    if event_type not in KNOWN_CASE_EVENTS:
        raise ValueError(f"Unknown simple_agent case event: {event_type!r}")
    event = SimpleAgentCaseEvent(
        session_id=session_id,
        event_type=event_type,
        actor_type=actor_type,
        actor_id=actor_id,
        payload=dict(payload or {}),
    )
    db.add(event)
    return event


def event_to_dict(event: SimpleAgentCaseEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "session_id": event.session_id,
        "event_type": event.event_type,
        "actor_type": event.actor_type,
        "actor_id": event.actor_id,
        "payload": event.payload or {},
        "created_at": utc_iso(event.created_at),
    }


async def announce_case_events(
    events: Sequence[SimpleAgentCaseEvent] | Iterable[SimpleAgentCaseEvent],
    *,
    patient_id: str | None = None,
    staff: bool = True,
) -> None:
    """Publish committed events on the bus. Call only after ``commit()``."""
    bus = get_event_bus()
    for event in events:
        wire = {
            "session_id": event.session_id,
            "event_id": event.id,
            "event_type": event.event_type,
            **{k: v for k, v in (event.payload or {}).items() if k in _WIRE_PAYLOAD_KEYS},
        }
        await bus.publish(simple_case_topic(event.session_id), EVENT_CASE_STATUS_CHANGED, wire)
        if staff:
            await bus.publish(SIMPLE_STAFF_QUEUE_TOPIC, EVENT_CASE_STATUS_CHANGED, wire)
        if patient_id and event.event_type in PATIENT_VISIBLE_EVENTS:
            await bus.publish(simple_patient_topic(patient_id), EVENT_CASE_STATUS_CHANGED, wire)


# Only non-clinical routing hints travel on the wire; clinical content is
# always re-read over authenticated REST.
_WIRE_PAYLOAD_KEYS = frozenset(
    {"attention_required", "review_status", "decision_type", "final_esi", "follow_up_flagged"}
)
