"""Patient check-ins after a simple_agent case is closed ("theo dõi sau kết quả").

The nurse's decision closes the case (``HANDED_OFF``) and, with it, the
care-team channel. A follow-up fills the gap that leaves: for a bounded window
the patient can say how they are now, where they went for care, and add a
note. Everything clinical here is deterministic:

- the note is screened by ``screen_patient_message`` -- the same pre-LLM
  emergency screen a triage message gets -- before anything is stored;
- the reply text is fixed and reviewed, never generated;
- a follow-up never changes the nurse's ESI and never reopens the case.
  Worse symptoms are a new episode: the patient is routed to a new triage
  session, whose own opening goes through the flagged-opening path (D1).

Pure helpers only: the routes own the database and the transaction.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from src.models.db_models import SimpleAgentFollowUp
from src.simple_agent.emergency_screen import EmergencySignal

FollowUpStatus = Literal["BETTER", "SAME", "WORSE", "SOUGHT_CARE"]
CareSetting = Literal["CLINIC", "EMERGENCY", "ADMITTED"]
NextStep = Literal["EMERGENCY", "RETRIAGE", "CONTINUE_PLAN"]

#: How long after the nurse's decision a case accepts check-ins.
FOLLOW_UP_WINDOW_DAYS = 14
#: Hard cap per case, so one case cannot become an unbounded free-text log.
MAX_FOLLOW_UPS_PER_CASE = 30
MAX_FOLLOW_UP_NOTE_LENGTH = 1000


def follow_up_closes_at(reviewed_at: datetime | None) -> datetime | None:
    """End of the check-in window, counted from the nurse's decision."""
    return reviewed_at + timedelta(days=FOLLOW_UP_WINDOW_DAYS) if reviewed_at else None


def follow_up_open(
    *, review_status: str | None, reviewed_at: datetime | None, count: int, now: datetime
) -> bool:
    """Whether a case accepts a new check-in right now."""
    closes_at = follow_up_closes_at(reviewed_at)
    return (
        review_status == "HANDED_OFF"
        and closes_at is not None
        and now < closes_at
        and count < MAX_FOLLOW_UPS_PER_CASE
    )


def next_step_for(status: str, signal: EmergencySignal | None) -> NextStep:
    """What the patient should do after this check-in.

    The emergency screen wins over everything the patient ticked: "đỡ hơn"
    with a note about crushing chest pain is still an emergency.
    """
    if signal is not None:
        return "EMERGENCY"
    if status == "WORSE":
        return "RETRIAGE"
    return "CONTINUE_PLAN"


def follow_up_safety_message(signal: EmergencySignal) -> str:
    """Fixed patient-facing text for a screen hit on a follow-up note.

    Unlike ``emergency_guidance`` this does not say the case went to the
    front of a queue: the case is closed, so the honest instruction is to act
    now rather than wait for a reply.
    """
    if signal.kind == "SELF_HARM":
        return (
            "Mình rất tiếc vì bạn đang phải trải qua điều này. Nếu bạn đang nghĩ tới việc làm hại bản thân, "
            "hãy gọi 115 ngay hoặc nói với một người đang ở gần bạn."
        )
    return (
        f"Lưu ý an toàn: bạn có nhắc tới {signal.label}. Nếu tình trạng này đang hoặc vừa xảy ra, "
        "hãy gọi cấp cứu 115 ngay hoặc nhờ người đưa bạn đến cơ sở cấp cứu gần nhất. "
        "Đừng chờ điều dưỡng trả lời."
    )


def signal_of(row: SimpleAgentFollowUp) -> EmergencySignal | None:
    """The stored screen hit of a check-in, rebuilt for a replayed request."""
    if not row.safety_rule_id:
        return None
    return EmergencySignal(row.safety_rule_id, row.safety_kind or "EMERGENCY", row.safety_label or "", "")


def follow_up_to_dict(row: SimpleAgentFollowUp) -> dict[str, Any]:
    """Wire shape of one check-in, shared by the patient and nurse routes."""
    return {
        "id": row.id,
        "session_id": row.session_id,
        "status": row.status,
        "care_setting": row.care_setting,
        "note": row.note,
        "flagged": bool(row.safety_rule_id),
        "safety_label": row.safety_label,
        "created_at": f"{row.created_at.isoformat()}Z",
    }


def summarize_follow_ups(rows: list[SimpleAgentFollowUp]) -> dict[str, dict[str, Any]]:
    """Per-session count / latest check-in, for the session list (one fold)."""
    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = summary.setdefault(row.session_id, {"count": 0, "last_at": None, "last_status": None})
        entry["count"] += 1
        if entry["last_at"] is None or row.created_at >= entry["last_at"]:
            entry["last_at"] = row.created_at
            entry["last_status"] = row.status
    return summary
