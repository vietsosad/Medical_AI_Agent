"""Patient-side routes of the ``simple_agent`` triage flow (candidate main flow).

Decided 05/12/2026 (docs/adr/ADR-0001-simple-agent-main-flow.md): this is the
candidate flow for new cases; DeepAgent stays readable for history. The routes
return SimpleTriageAgent's native ``{"session_id", "message", "decision"}``.

Persistence is split across concerns, on purpose:

- ``SimpleAgentSessionRecord`` -- raw engine state (the ``Session`` dataclass),
  needed so any worker can resume Phase A/B/C mid-conversation.
- ``SimpleAgentChatSession`` -- the domain-level case: open or closed, the
  emergency flag, the AI proposal, the corpus release it was made against.
- ``SimpleAgentChatMessage`` -- the full, untruncated message history.
- ``SimpleAgentNurseReview`` -- created here, in the same transaction, the
  moment a case becomes reviewable (flagged or completed); the nurse router
  owns every later transition.
- ``SimpleAgentCaseEvent`` -- durable event log, written with each change.

Safety contract of a turn (roadmap P0):

1. the deterministic emergency screen runs on the raw text before any model;
2. a hit is committed -- case, flag, opening message, review row, event -- and
   announced to the nurse queue *before* the model is called;
3. the model turn is bounded by ``simple_agent_turn_timeout_seconds``; if it
   fails or times out on a flagged turn, the patient still gets HTTP 200 with
   the fixed, reviewed 115 guidance and the case stays in the queue;
4. a client-minted ``client_message_id`` makes every send idempotent: a retry
   returns the turn already recorded, never a second case or a second turn.
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import timedelta
from typing import Any, Literal

from asyncer import asyncify
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from src.agents.simple_agent_runtime import SimpleAgentTurnTimeoutError, get_simple_agent_runtime
from src.api.dependencies import PatientUserDep, SessionDep
from src.config import get_settings
from src.models.db_models import (
    EHRProfile,
    SimpleAgentCaseEvent,
    SimpleAgentChatMessage,
    SimpleAgentChatSession,
    SimpleAgentFollowUp,
    SimpleAgentNurseReview,
    SimpleAgentSessionRecord,
    User,
    get_utc_now,
)
from src.services.sbar_pdf import SbarPdfData, build_sbar_pdf
from src.services.simple_nurse_dashboard import esi_from_matched_levels
from src.simple_agent.case_events import (
    AI_PROPOSAL_RECORDED,
    CASE_FLAGGED,
    FOLLOW_UP_RECORDED,
    INSUFFICIENT_EVIDENCE_RECORDED,
    MODEL_FALLBACK_SERVED,
    PATIENT_VISIBLE_EVENTS,
    announce_case_events,
    record_case_event,
)
from src.simple_agent.emergency_screen import EmergencySignal, emergency_guidance, screen_patient_message
from src.simple_agent.follow_ups import (
    FOLLOW_UP_WINDOW_DAYS,
    MAX_FOLLOW_UP_NOTE_LENGTH,
    MAX_FOLLOW_UPS_PER_CASE,
    follow_up_closes_at,
    follow_up_open,
    follow_up_safety_message,
    follow_up_to_dict,
    next_step_for,
    signal_of,
    summarize_follow_ups,
)
from src.simple_agent.keyed_locks import KeyedLocks
from src.simple_agent.outcome import ALERT
from src.simple_agent.persistence import deserialize_session, serialize_session
from src.simple_agent.realtime import (
    EVENT_MESSAGE_CREATED,
    SIMPLE_STAFF_QUEUE_TOPIC,
    get_event_bus,
    simple_case_topic,
)
from src.simple_agent.sbar import build_simple_agent_sbar
from src.simple_agent.session import Session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/simple-triage", tags=["Simple Agent Triage"])

_TURN_FAILED_DETAIL = (
    "Không thể xử lý lượt hội thoại này do lỗi kết nối tới dịch vụ AI. Vui lòng thử gửi lại. "
    "Nếu đang có dấu hiệu nguy kịch, hãy gọi cấp cứu 115 ngay."
)
# Appended to the fixed 115 guidance when the model fails on a flagged turn.
# Every clause is true at the moment it is shown: the case was committed to
# the nurse queue before the model was even called.
_SAFETY_FALLBACK_NOTE = (
    "Trợ lý AI đang phản hồi chậm nên chưa hỏi tiếp được lúc này. "
    "Ca của bạn đã được đưa ngay vào hàng đợi của điều dưỡng trực và đang chờ người nhận. "
    "Bạn vẫn có thể gửi thêm mô tả; nếu tình trạng nặng lên, hãy gọi 115 ngay."
)
_TURN_IN_PROGRESS_DETAIL = "Tin nhắn này đang được xử lý. Vui lòng đợi giây lát rồi tải lại phiên."
_FALLBACK_REASON_TIMEOUT = "MODEL_TIMEOUT_SAFETY_FALLBACK"
_FALLBACK_REASON_ERROR = "MODEL_ERROR_SAFETY_FALLBACK"
_PENDING_REASON = "TURN_IN_PROGRESS_SAFETY_NOTICE"

# The only two decision.py actions that end a conversation -- everything else
# (ASK_NEXT, ASK_CONFIRMATION, ASK_CLARIFICATION, RESPOND, REFUSE) keeps the
# session open for another turn. See src/simple_agent/agent.py's process_turn.
_TERMINAL_ACTIONS = {"RETURN_MATCH", "RETURN_INCOMPLETE"}
_CARE_TEAM_CHANNEL = "CARE_TEAM"
# Same terminal value as SimpleAgentNurseReview.review_status in
# routes_nurse_simple.py.
_REVIEW_HANDED_OFF = "HANDED_OFF"
_MAX_MESSAGE_LENGTH = 4000
_DEFAULT_UNACKNOWLEDGED_ALERT_MINUTES = 5

# Serialises everything that touches one case / one opening submission in
# this process, so a retry waits for the original and then replays it.
_turn_locks = KeyedLocks()


class SimpleTriageMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=_MAX_MESSAGE_LENGTH)
    # Minted by the client once per outgoing message and reused on every
    # retry of that same message: the server's idempotency key.
    client_message_id: str | None = Field(default=None, min_length=8, max_length=64)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value


class StartSimpleTriageRequest(SimpleTriageMessageRequest):
    # Which EHR profile card this conversation is about -- "chọn thẻ của
    # tôi" or "chọn thẻ người thân" in the patient-facing picker. None means
    # the patient picked "ẩn danh / người mới" (anonymous): no demographics
    # are known, and requires_sex-gated fact targets (see agent.py's
    # _sex_compatible) stay askable exactly as before this field existed.
    profile_id: str | None = None


class SendStaffMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=_MAX_MESSAGE_LENGTH)
    client_message_id: str | None = None


class SubmitFollowUpRequest(BaseModel):
    """One check-in after the nurse closed the case (see src/simple_agent/follow_ups.py)."""

    status: Literal["BETTER", "SAME", "WORSE", "SOUGHT_CARE"]
    care_setting: Literal["CLINIC", "EMERGENCY", "ADMITTED"] | None = None
    note: str | None = Field(default=None, max_length=MAX_FOLLOW_UP_NOTE_LENGTH)
    client_message_id: str | None = Field(default=None, min_length=8, max_length=64)

    @field_validator("note")
    @classmethod
    def _blank_note_is_none(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def _care_setting_only_when_sought_care(self) -> SubmitFollowUpRequest:
        if self.care_setting is not None and self.status != "SOUGHT_CARE":
            raise ValueError("care_setting chỉ dùng khi status là SOUGHT_CARE")
        return self


def _require_enabled() -> None:
    if not get_settings().simple_agent_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="simple_agent pilot is disabled (set SIMPLE_AGENT_ENABLED=true to enable it locally).",
        )


# -- engine-state (SimpleAgentSessionRecord) (de)serialization --------------


def _record_to_session_dict(record: SimpleAgentSessionRecord) -> dict[str, Any]:
    return {
        "subject_type": record.subject_type,
        "subject_label": record.subject_label,
        "parked_subjects": record.parked_subjects,
        "concepts": record.concepts,
        "concept_order": record.concept_order,
        "facts": record.facts,
        "qualitative_observations": record.qualitative_observations,
        "unknown_facts": record.unknown_facts,
        "needs_precision": record.needs_precision,
        "seen_atom_ids": record.seen_atom_ids,
        # `or {}`: rows written before this column existed (real pilot rows
        # predate MIN_ATOM_RELEVANCE_SCORE_FOR_PROACTIVE_ASK) read it back as
        # NULL via the additive-column migration -- treat as "no confidence
        # data yet", same default deserialize_session already falls back to.
        "atom_relevance_score": record.atom_relevance_score or {},
        "retrieval_query": record.retrieval_query,
        "card_gender": record.card_gender,
        "card_relationship": record.card_relationship,
        "last_question": record.last_question,
        "stale_question_streak": record.stale_question_streak,
        "confirmation_offered": record.confirmation_offered,
        "resource_count_estimated": record.resource_count_estimated,
        "resource_count_hypothesis": record.resource_count_hypothesis,
        # NULL on rows saved before the column existed: no estimate was used.
        "resource_count_hypothesis_used": bool(record.resource_count_hypothesis_used),
        "history": record.history,
        "tool_log_tail": record.tool_log_tail,
    }


def _apply_session_dict_to_record(record: SimpleAgentSessionRecord, data: dict[str, Any]) -> None:
    record.subject_type = data["subject_type"]
    record.subject_label = data["subject_label"]
    record.parked_subjects = data["parked_subjects"]
    record.concepts = data["concepts"]
    record.concept_order = data["concept_order"]
    record.facts = data["facts"]
    record.qualitative_observations = data["qualitative_observations"]
    record.unknown_facts = data["unknown_facts"]
    record.needs_precision = data["needs_precision"]
    record.seen_atom_ids = data["seen_atom_ids"]
    record.atom_relevance_score = data["atom_relevance_score"]
    record.retrieval_query = data.get("retrieval_query")
    record.card_gender = data.get("card_gender")
    record.card_relationship = data.get("card_relationship")
    record.last_question = data["last_question"]
    record.stale_question_streak = data["stale_question_streak"]
    record.confirmation_offered = data["confirmation_offered"]
    record.resource_count_estimated = data["resource_count_estimated"]
    record.resource_count_hypothesis = data.get("resource_count_hypothesis")
    record.resource_count_hypothesis_used = bool(data.get("resource_count_hypothesis_used"))
    record.history = data["history"]
    record.tool_log_tail = data["tool_log_tail"]
    record.updated_at = get_utc_now()


def _engine_with_patient_message(base: Session, message: str) -> Session:
    """A copy of ``base`` that remembers the patient's message.

    A copy, never ``base`` itself: ``base`` may still be handed to the runtime
    as ``restore``, and the agent remembers the message on its own.
    """
    engine = deserialize_session(serialize_session(base))
    engine.remember_turn("patient", message)
    return engine


# -- corpus provenance ---------------------------------------------------------


def _release_stamp(runtime: Any) -> dict[str, str] | None:
    release = getattr(runtime, "corpus_release", None)
    if release is None:
        release = getattr(getattr(runtime, "corpus", None), "release", None)
    return release.stamp() if release is not None else None


def _stamp_result(result: dict[str, Any], stamp: dict[str, str] | None) -> None:
    if stamp:
        result["decision"]["corpus_release"] = stamp


# -- domain session control + message history --------------------------------


def _agent_row(*, session_id: str, turn_index: int, result: dict[str, Any]) -> SimpleAgentChatMessage:
    decision = result["decision"]
    return SimpleAgentChatMessage(
        session_id=session_id, turn_index=turn_index, sender="AGENT", content=result["message"],
        route=decision.get("route"), action=decision.get("action"),
        question_target_id=decision.get("question_target_id"), decision_snapshot=decision,
    )


def _patient_row(
    *, session_id: str, turn_index: int, message: str, client_message_id: str | None
) -> SimpleAgentChatMessage:
    return SimpleAgentChatMessage(
        session_id=session_id, turn_index=turn_index, sender="PATIENT", content=message,
        client_message_id=client_message_id,
    )


def _raise_attention(chat_session: SimpleAgentChatSession, signal: EmergencySignal) -> bool:
    """Flag the case for the nurse queue; returns whether this call raised it."""
    if chat_session.attention_required:
        return False
    chat_session.attention_required = True
    chat_session.attention_reason = signal.label
    chat_session.attention_rule_id = signal.rule_id
    chat_session.attention_raised_at = get_utc_now()
    return True


def _apply_emergency_signal(result: dict[str, Any], signal: EmergencySignal) -> None:
    """Put the fixed 115 instruction in front of this turn's reply."""
    decision = result["decision"]
    decision["safety_alert"] = signal.as_dict()
    levels = decision.get("matched_esi_levels") or []
    # A decisive ESI 1/2 outcome already carries its own fixed 115 message.
    if decision.get("action") == "RETURN_MATCH" and levels and min(levels) <= 2:
        return
    result["message"] = f"{emergency_guidance(signal)}\n\n{result['message']}"


def _safety_result(signal: EmergencySignal, engine: Session, reason: str) -> dict[str, Any]:
    """The fixed reply served when the model cannot answer a flagged turn.

    Shaped like a normal turn (every field the patient UI validates) so the
    conversation simply continues; ``degraded`` tells the UI why.
    """
    return {
        "message": f"{emergency_guidance(signal)}\n\n{_SAFETY_FALLBACK_NOTE}",
        "decision": {
            "route": "GUARDRAIL",
            "action": "RESPOND",
            "reason": reason,
            "subject_type": engine.subject_type,
            "subject_label": engine.subject_label or None,
            "concepts": sorted(engine.concepts),
            "retrieved_protocol_atoms": 0,
            "accepted_fact_ids": [],
            "qualitative_observation_ids": [],
            "asserted_concept_ids": [],
            "negated_concept_ids": [],
            "supported_protocol_atoms": 0,
            "unresolved_protocol_requirements": 0,
            "question_target_id": None,
            "matched_esi_levels": [],
            "matched_atoms": [],
            "status_v2": ALERT,
            "status_reasons": [],
            "safety_alert": signal.as_dict(),
            "degraded": True,
        },
    }


def _apply_turn_outcome_to_chat_session(chat_session: SimpleAgentChatSession, result: dict[str, Any]) -> None:
    decision = result["decision"]
    now = get_utc_now()
    chat_session.turn_count += 1
    chat_session.last_activity_at = now
    if decision.get("action") in _TERMINAL_ACTIONS:
        chat_session.status = "COMPLETED"
        chat_session.final_route = decision.get("route")
        chat_session.final_action = decision.get("action")
        chat_session.matched_esi_levels = decision.get("matched_esi_levels") or []
        chat_session.ai_proposed_esi = esi_from_matched_levels(chat_session.matched_esi_levels)
        chat_session.final_message = result["message"]
        chat_session.final_concepts = decision.get("concepts") or []
        chat_session.completed_at = now


async def _ensure_review_row(session: SessionDep, session_id: str) -> None:
    """Create the nurse-review row when a case becomes reviewable.

    The chat session row must already be flushed (FK). Idempotent.
    """
    exists = (
        await session.execute(
            select(SimpleAgentNurseReview.session_id).where(SimpleAgentNurseReview.session_id == session_id)
        )
    ).scalars().first()
    if exists is None:
        session.add(SimpleAgentNurseReview(session_id=session_id))


async def _stage_flag(
    session: SessionDep, chat_session: SimpleAgentChatSession, signal: EmergencySignal, turn_index: int
) -> SimpleAgentCaseEvent:
    await session.flush()
    await _ensure_review_row(session, chat_session.session_id)
    return record_case_event(
        session,
        session_id=chat_session.session_id,
        event_type=CASE_FLAGGED,
        actor_type="SYSTEM",
        payload={
            "attention_required": True,
            "rule_id": signal.rule_id,
            "label": signal.label,
            "kind": signal.kind,
            "turn_index": turn_index,
        },
    )


async def _stage_outcome(
    session: SessionDep, chat_session: SimpleAgentChatSession, result: dict[str, Any]
) -> list[SimpleAgentCaseEvent]:
    decision = result["decision"]
    if decision.get("action") not in _TERMINAL_ACTIONS:
        return []
    await session.flush()
    await _ensure_review_row(session, chat_session.session_id)
    # A proposal and an ending without enough evidence are different events
    # (plan P0-06): only the first is something a nurse confirms or overrides.
    proposed = chat_session.ai_proposed_esi is not None
    return [
        record_case_event(
            session,
            session_id=chat_session.session_id,
            event_type=AI_PROPOSAL_RECORDED if proposed else INSUFFICIENT_EVIDENCE_RECORDED,
            actor_type="SYSTEM",
            payload={
                "final_action": chat_session.final_action,
                "ai_proposed_esi": chat_session.ai_proposed_esi,
                "matched_esi_levels": chat_session.matched_esi_levels,
                "status_v2": decision.get("status_v2"),
                "status_reasons": list(decision.get("status_reasons") or []),
                "corpus_release_id": chat_session.corpus_release_id,
            },
        )
    ]


async def _serve_safety_fallback(
    session: SessionDep,
    *,
    chat_session: SimpleAgentChatSession,
    engine_after_patient: Session,
    turn_index: int,
    signal: EmergencySignal,
    failure: BaseException,
) -> dict[str, Any]:
    """Record and return the fixed safety reply for a flagged turn whose model failed."""
    reason = _FALLBACK_REASON_TIMEOUT if isinstance(failure, SimpleAgentTurnTimeoutError) else _FALLBACK_REASON_ERROR
    result = _safety_result(signal, engine_after_patient, reason)
    chat_session.turn_count += 1
    chat_session.last_activity_at = get_utc_now()
    session.add(chat_session)
    session.add(_agent_row(session_id=chat_session.session_id, turn_index=turn_index, result=result))
    event = record_case_event(
        session,
        session_id=chat_session.session_id,
        event_type=MODEL_FALLBACK_SERVED,
        actor_type="SYSTEM",
        payload={"turn_index": turn_index, "reason": reason},
    )
    await session.commit()
    await announce_case_events([event], patient_id=chat_session.patient_id)
    return {"session_id": chat_session.session_id, **result}


async def _replay_turn(session: SessionDep, chat_session: SimpleAgentChatSession, turn_index: int) -> dict[str, Any]:
    """Return the turn already recorded for a retried submission."""
    agent_row = (
        await session.execute(
            select(SimpleAgentChatMessage)
            .where(
                SimpleAgentChatMessage.session_id == chat_session.session_id,
                SimpleAgentChatMessage.turn_index == turn_index,
                SimpleAgentChatMessage.sender == "AGENT",
                or_(SimpleAgentChatMessage.channel == "TRIAGE", SimpleAgentChatMessage.channel.is_(None)),
            )
            .order_by(SimpleAgentChatMessage.created_at.desc())
        )
    ).scalars().first()
    if agent_row is not None:
        return {
            "session_id": chat_session.session_id,
            "message": agent_row.content,
            "decision": agent_row.decision_snapshot or {},
            "replayed": True,
        }
    # The original request is still running (another worker). A flagged
    # message still gets its safety instruction now; nothing is persisted.
    patient_text = (
        await session.execute(
            select(SimpleAgentChatMessage.content).where(
                SimpleAgentChatMessage.session_id == chat_session.session_id,
                SimpleAgentChatMessage.turn_index == turn_index,
                SimpleAgentChatMessage.sender == "PATIENT",
            )
        )
    ).scalars().first()
    signal = screen_patient_message(patient_text or chat_session.initial_message)
    if signal is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_TURN_IN_PROGRESS_DETAIL)
    return {"session_id": chat_session.session_id, "replayed": True, **_safety_result(signal, Session(), _PENDING_REASON)}


async def _find_started_session(
    session: SessionDep, patient_id: str, submission_id: str
) -> SimpleAgentChatSession | None:
    return (
        await session.execute(
            select(SimpleAgentChatSession).where(
                SimpleAgentChatSession.patient_id == patient_id,
                SimpleAgentChatSession.start_submission_id == submission_id,
            )
        )
    ).scalars().first()


async def _find_patient_turn(
    session: SessionDep, session_id: str, client_message_id: str
) -> SimpleAgentChatMessage | None:
    return (
        await session.execute(
            select(SimpleAgentChatMessage).where(
                SimpleAgentChatMessage.session_id == session_id,
                SimpleAgentChatMessage.sender == "PATIENT",
                SimpleAgentChatMessage.client_message_id == client_message_id,
                or_(SimpleAgentChatMessage.channel == "TRIAGE", SimpleAgentChatMessage.channel.is_(None)),
            )
        )
    ).scalars().first()


# -- read models ---------------------------------------------------------------


async def _review_info_by_session(session: SessionDep, session_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Batch-fetch `SimpleAgentNurseReview` + reviewer display name for a set
    of sessions, one query -- used by the list endpoint (all of a patient's
    sessions at once), the detail endpoint, and the PDF endpoint (a single
    session), so review status/reviewer-name logic lives in exactly one
    place instead of being re-derived per call site (see history-page plan).
    """
    if not session_ids:
        return {}
    rows = (
        await session.execute(
            select(SimpleAgentNurseReview, User)
            .outerjoin(User, SimpleAgentNurseReview.assigned_nurse_id == User.id)
            .where(SimpleAgentNurseReview.session_id.in_(session_ids))
        )
    ).all()
    return {
        review.session_id: {
            "review_status": review.review_status,
            "is_overridden": review.is_overridden,
            "final_esi": review.final_esi,
            "decision_type": review.decision_type,
            "decision_reason_code": review.decision_reason_code,
            "decision_note": review.decision_note,
            "reviewer_name": user.full_name if user else None,
            "reviewed_at": review.decided_at or review.handed_off_at,
            # A human has seen the case: explicit acknowledgement, a claim,
            # or a decision -- whichever came first.
            "acknowledged_at": min(
                (moment for moment in (review.alert_acknowledged_at, review.claimed_at, review.decided_at) if moment),
                default=None,
            ),
        }
        for review, user in rows
    }


async def _unread_from_staff_by_session(session: SessionDep, session_ids: list[str]) -> dict[str, int]:
    """Batch-count unread NURSE care-team messages per session, one query."""
    if not session_ids:
        return {}
    rows = (
        await session.execute(
            select(SimpleAgentChatMessage.session_id, func.count())
            .where(
                SimpleAgentChatMessage.session_id.in_(session_ids),
                SimpleAgentChatMessage.channel == _CARE_TEAM_CHANNEL,
                SimpleAgentChatMessage.sender == "NURSE",
                SimpleAgentChatMessage.read_at.is_(None),
            )
            .group_by(SimpleAgentChatMessage.session_id)
        )
    ).all()
    return dict(rows)


async def _follow_up_info_by_session(session: SessionDep, session_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Batch count / latest check-in per session, one query (capped per case)."""
    if not session_ids:
        return {}
    rows = (
        await session.execute(select(SimpleAgentFollowUp).where(SimpleAgentFollowUp.session_id.in_(session_ids)))
    ).scalars().all()
    return summarize_follow_ups(list(rows))


def _map_pilot_review_status(review_info: dict[str, Any] | None) -> str:
    """Collapse the pilot's review_status + is_overridden into the 3-value
    vocabulary `services/sbar_pdf.py` already understands. Used for the
    history-page filter/badge *and* the PDF export, so "pending" vs
    "reviewed" is defined exactly once.
    """
    if not review_info or review_info["review_status"] != _REVIEW_HANDED_OFF:
        return "PENDING_REVIEW"
    return "OVERRIDDEN" if review_info["is_overridden"] else "APPROVED"


def _iso_utc(moment: Any) -> str | None:
    return f"{moment.isoformat()}Z" if moment else None


def _escalation_due(chat_session: SimpleAgentChatSession, review_info: dict[str, Any] | None) -> bool:
    """A flagged case no human has acknowledged within the configured window.

    This is the "no one on shift" path: the patient UI then tells them not to
    wait for the queue (call 115 / go to the nearest facility).
    """
    if not chat_session.attention_required or chat_session.attention_raised_at is None:
        return False
    if review_info and (review_info.get("acknowledged_at") or review_info["review_status"] == _REVIEW_HANDED_OFF):
        return False
    minutes = getattr(get_settings(), "simple_agent_unacknowledged_alert_minutes", _DEFAULT_UNACKNOWLEDGED_ALERT_MINUTES)
    return get_utc_now() - chat_session.attention_raised_at >= timedelta(minutes=minutes)


def _follow_up_block(review_info: dict[str, Any] | None, follow_up_info: dict[str, Any] | None) -> dict[str, Any]:
    """Whether the case takes a check-in now, and how many it already has."""
    reviewed_at = review_info.get("reviewed_at") if review_info else None
    count = follow_up_info["count"] if follow_up_info else 0
    return {
        "follow_up_open": follow_up_open(
            review_status=review_info.get("review_status") if review_info else None,
            reviewed_at=reviewed_at,
            count=count,
            now=get_utc_now(),
        ),
        "follow_up_closes_at": _iso_utc(follow_up_closes_at(reviewed_at)),
        "follow_up_count": count,
        "last_follow_up_at": _iso_utc(follow_up_info["last_at"]) if follow_up_info else None,
        "last_follow_up_status": follow_up_info["last_status"] if follow_up_info else None,
    }


def _chat_session_summary(
    chat_session: SimpleAgentChatSession,
    review_info: dict[str, Any] | None = None,
    unread_from_staff: int = 0,
    follow_up_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "session_id": chat_session.session_id,
        "status": chat_session.status,
        "profile_id": chat_session.profile_id,
        "initial_message": chat_session.initial_message,
        "turn_count": chat_session.turn_count,
        "started_at": chat_session.started_at.isoformat(),
        "last_activity_at": chat_session.last_activity_at.isoformat(),
        "completed_at": chat_session.completed_at.isoformat() if chat_session.completed_at else None,
        "final_route": chat_session.final_route,
        "final_action": chat_session.final_action,
        "matched_esi_levels": chat_session.matched_esi_levels,
        "final_message": chat_session.final_message,
        "final_concepts": chat_session.final_concepts,
        # Nurse-review info, read-only join against SimpleAgentNurseReview.
        # `review_status` is the raw WAITING_REVIEW/ASSIGNED/PARKED/HANDED_OFF
        # value; `review_display_status` is the 3-value form the UI badges on.
        "review_status": review_info["review_status"] if review_info else None,
        "is_overridden": review_info["is_overridden"] if review_info else False,
        "final_esi": review_info["final_esi"] if review_info else None,
        "decision_type": review_info["decision_type"] if review_info else None,
        "decision_reason_code": review_info["decision_reason_code"] if review_info else None,
        "decision_note": review_info["decision_note"] if review_info else None,
        "reviewer_name": review_info["reviewer_name"] if review_info else None,
        "reviewed_at": _iso_utc(review_info["reviewed_at"]) if review_info else None,
        "review_display_status": _map_pilot_review_status(review_info),
        # Unread NURSE care-team replies -- lets the patient's session list/
        # sidebar show "có tin mới" without needing that exact session open.
        "unread_from_staff": unread_from_staff,
        # Emergency flag lifecycle, so the patient knows whether a human has
        # seen it yet -- and what to do when nobody has.
        "attention_required": bool(chat_session.attention_required),
        "attention_reason": chat_session.attention_reason,
        "attention_raised_at": _iso_utc(chat_session.attention_raised_at),
        "attention_acknowledged_at": _iso_utc(review_info.get("acknowledged_at")) if review_info else None,
        "escalation_due": _escalation_due(chat_session, review_info),
        "corpus_release_id": chat_session.corpus_release_id,
        # "Theo dõi sau kết quả": open for FOLLOW_UP_WINDOW_DAYS after the
        # nurse's decision; see src/simple_agent/follow_ups.py.
        **_follow_up_block(review_info, follow_up_info),
    }


# -- turns -----------------------------------------------------------------------


async def _initial_engine_session(
    session: SessionDep, current_user: User, profile_id: str | None
) -> Session | None:
    """Engine seed from the chosen EHR card; 404 for a card that is not the user's."""
    if not profile_id:
        return None
    profile = (
        await session.execute(
            select(EHRProfile).where(EHRProfile.id == profile_id, EHRProfile.user_id == current_user.id)
        )
    ).scalars().first()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy hồ sơ y tế tương thích.")
    return Session(card_gender=profile.gender, card_relationship=profile.relationship_type)


async def _start_once(payload: StartSimpleTriageRequest, current_user: User, session: SessionDep) -> dict[str, Any]:
    runtime = get_simple_agent_runtime()
    initial_session = await _initial_engine_session(session, current_user, payload.profile_id)
    session_id = str(uuid.uuid4())
    stamp = _release_stamp(runtime)
    chat_session = SimpleAgentChatSession(
        session_id=session_id,
        patient_id=current_user.id,
        initial_message=payload.message,
        profile_id=payload.profile_id,
        start_submission_id=payload.client_message_id,
        corpus_release_id=stamp["release_id"] if stamp else None,
        corpus_checksum=stamp["checksum"] if stamp else None,
    )
    patient_row = _patient_row(
        session_id=session_id, turn_index=0, message=payload.message, client_message_id=payload.client_message_id
    )
    record = SimpleAgentSessionRecord(session_id=session_id, patient_id=current_user.id)
    signal = screen_patient_message(payload.message)

    if signal is None:
        # Nothing is persisted before the model answers, so a failed opening
        # is safe to retry with the same client_message_id.
        try:
            result = await runtime.process_turn(session_id, payload.message, restore=initial_session)
        except Exception:
            logger.exception("simple_agent /start turn failed | session=%s", session_id)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_TURN_FAILED_DETAIL) from None
        _apply_session_dict_to_record(record, serialize_session(runtime.export_session(session_id)))
        _stamp_result(result, stamp)
        _apply_turn_outcome_to_chat_session(chat_session, result)
        session.add_all([record, chat_session, patient_row])
        session.add(_agent_row(session_id=session_id, turn_index=0, result=result))
        events = await _stage_outcome(session, chat_session, result)
        try:
            await session.commit()
        except IntegrityError:
            runtime.discard_session(session_id)
            raise
        await announce_case_events(events, patient_id=current_user.id)
        return {"session_id": session_id, **result}

    # Flagged opening (roadmap P0): case, flag, opening message, review row
    # and event commit together, and the nurse queue hears about it, before
    # the model is called. A hung or failed model can delay the conversation,
    # never the alert.
    engine_after_patient = _engine_with_patient_message(initial_session or Session(), payload.message)
    _apply_session_dict_to_record(record, serialize_session(engine_after_patient))
    _raise_attention(chat_session, signal)
    session.add_all([record, chat_session, patient_row])
    flag_event = await _stage_flag(session, chat_session, signal, turn_index=0)
    await session.commit()
    await announce_case_events([flag_event], patient_id=current_user.id)

    try:
        result = await runtime.process_turn(session_id, payload.message, restore=initial_session)
    except Exception as exc:
        logger.exception("simple_agent /start turn failed on a flagged opening | session=%s", session_id)
        return await _serve_safety_fallback(
            session,
            chat_session=chat_session,
            engine_after_patient=engine_after_patient,
            turn_index=0,
            signal=signal,
            failure=exc,
        )

    _apply_session_dict_to_record(record, serialize_session(runtime.export_session(session_id)))
    _stamp_result(result, stamp)
    _apply_emergency_signal(result, signal)
    _apply_turn_outcome_to_chat_session(chat_session, result)
    session.add_all([record, chat_session])
    session.add(_agent_row(session_id=session_id, turn_index=0, result=result))
    events = await _stage_outcome(session, chat_session, result)
    await session.commit()
    await announce_case_events(events, patient_id=current_user.id)
    return {"session_id": session_id, **result}


@router.post("/start", status_code=status.HTTP_200_OK)
async def start_simple_triage(
    payload: StartSimpleTriageRequest,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    submission_id = payload.client_message_id
    if not submission_id:
        return await _start_once(payload, current_user, session)

    async with _turn_locks.hold(("start", current_user.id, submission_id)):
        existing = await _find_started_session(session, current_user.id, submission_id)
        if existing is not None:
            return await _replay_turn(session, existing, turn_index=0)
        try:
            return await _start_once(payload, current_user, session)
        except IntegrityError:
            # Another worker committed the same submission first.
            await session.rollback()
            existing = await _find_started_session(session, current_user.id, submission_id)
            if existing is None:
                raise
            return await _replay_turn(session, existing, turn_index=0)


async def _continue_once(
    session_id: str, payload: SimpleTriageMessageRequest, current_user: User, session: SessionDep
) -> dict[str, Any]:
    chat_session = await _get_owned_chat_session(session_id, current_user.id, session)
    if payload.client_message_id:
        prior = await _find_patient_turn(session, session_id, payload.client_message_id)
        if prior is not None:
            return await _replay_turn(session, chat_session, prior.turn_index)
    if chat_session.status == "COMPLETED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phiên này đã kết thúc. Vui lòng bắt đầu phiên mới nếu cần hỏi thêm.",
        )

    record = (
        await session.execute(select(SimpleAgentSessionRecord).where(SimpleAgentSessionRecord.session_id == session_id))
    ).scalars().first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Thiếu bản ghi trạng thái engine cho phiên này -- dữ liệu không nhất quán.",
        )

    runtime = get_simple_agent_runtime()
    restore = None if runtime.has_hot_session(session_id) else deserialize_session(_record_to_session_dict(record))
    stamp = _release_stamp(runtime)
    turn_index = chat_session.turn_count
    patient_row = _patient_row(
        session_id=session_id, turn_index=turn_index, message=payload.message,
        client_message_id=payload.client_message_id,
    )

    # Committed and announced before the model runs: if the turn then fails,
    # the nurse queue still has the case and the patient still gets the 115 line.
    signal = screen_patient_message(payload.message)
    if signal and _raise_attention(chat_session, signal):
        session.add(chat_session)
        flag_event = await _stage_flag(session, chat_session, signal, turn_index=turn_index)
        await session.commit()
        await announce_case_events([flag_event], patient_id=current_user.id)

    try:
        result = await runtime.process_turn(session_id, payload.message, restore=restore)
    except Exception as exc:
        logger.exception("simple_agent /chat turn failed | session=%s", session_id)
        if signal is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_TURN_FAILED_DETAIL) from None
        engine_after_patient = _engine_with_patient_message(
            deserialize_session(_record_to_session_dict(record)), payload.message
        )
        _apply_session_dict_to_record(record, serialize_session(engine_after_patient))
        session.add_all([record, patient_row])
        return await _serve_safety_fallback(
            session,
            chat_session=chat_session,
            engine_after_patient=engine_after_patient,
            turn_index=turn_index,
            signal=signal,
            failure=exc,
        )

    _apply_session_dict_to_record(record, serialize_session(runtime.export_session(session_id)))
    _stamp_result(result, stamp)
    if signal:
        _apply_emergency_signal(result, signal)
    _apply_turn_outcome_to_chat_session(chat_session, result)
    session.add_all([record, chat_session, patient_row])
    session.add(_agent_row(session_id=session_id, turn_index=turn_index, result=result))
    events = await _stage_outcome(session, chat_session, result)
    await session.commit()
    await announce_case_events(events, patient_id=current_user.id)
    return {"session_id": session_id, **result}


@router.post("/chat/{session_id}", status_code=status.HTTP_200_OK)
async def continue_simple_triage(
    session_id: str,
    payload: SimpleTriageMessageRequest,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    # One turn at a time per case in this process: turn_index stays unique and
    # a retried client_message_id waits, then replays.
    async with _turn_locks.hold(("chat", session_id)):
        return await _continue_once(session_id, payload, current_user, session)


@router.get("/sessions/{session_id}/events", status_code=status.HTTP_200_OK)
async def get_simple_triage_session_events(
    session_id: str,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Patient-visible timeline of the case: flagged, seen by staff, decided.

    No staff identities, no staff-internal moves (park/restore/release).
    """
    _require_enabled()
    await _get_owned_chat_session(session_id, current_user.id, session)
    rows = (
        await session.execute(
            select(SimpleAgentCaseEvent)
            .where(
                SimpleAgentCaseEvent.session_id == session_id,
                SimpleAgentCaseEvent.event_type.in_(PATIENT_VISIBLE_EVENTS),
            )
            .order_by(SimpleAgentCaseEvent.id)
        )
    ).scalars().all()
    return {
        "session_id": session_id,
        "events": [
            {"id": row.id, "event_type": row.event_type, "created_at": _iso_utc(row.created_at)}
            for row in rows
        ],
    }


@router.get("/sessions", status_code=status.HTTP_200_OK)
async def list_simple_triage_sessions(
    current_user: PatientUserDep,
    session: SessionDep,
) -> list[dict[str, Any]]:
    """List the current user's simple-triage sessions, most recent first."""
    _require_enabled()
    rows = (
        await session.execute(
            select(SimpleAgentChatSession)
            .where(SimpleAgentChatSession.patient_id == current_user.id)
            .order_by(SimpleAgentChatSession.last_activity_at.desc())
        )
    ).scalars().all()
    session_ids = [row.session_id for row in rows]
    review_map = await _review_info_by_session(session, session_ids)
    unread_map = await _unread_from_staff_by_session(session, session_ids)
    follow_up_map = await _follow_up_info_by_session(session, session_ids)
    return [
        _chat_session_summary(
            row,
            review_map.get(row.session_id),
            unread_map.get(row.session_id, 0),
            follow_up_map.get(row.session_id),
        )
        for row in rows
    ]


@router.get("/sessions/{session_id}", status_code=status.HTTP_200_OK)
async def get_simple_triage_session(
    session_id: str,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Session control/status plus its full message history, for inspection."""
    _require_enabled()
    chat_session = (
        await session.execute(
            select(SimpleAgentChatSession).where(
                SimpleAgentChatSession.session_id == session_id,
                SimpleAgentChatSession.patient_id == current_user.id,
            )
        )
    ).scalars().first()
    if chat_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Phiên simple-triage không hợp lệ hoặc không thuộc về bạn.",
        )
    messages = (
        await session.execute(
            select(SimpleAgentChatMessage)
            .where(
                SimpleAgentChatMessage.session_id == session_id,
                # Care-team messages (added later, see care-team section below)
                # live in this same table but are a separate conversation --
                # excluded here exactly like get_session_messages() excludes
                # CARE_TEAM_CHANNEL for the real ChatMessage table.
                or_(SimpleAgentChatMessage.channel == "TRIAGE", SimpleAgentChatMessage.channel.is_(None)),
            )
            .order_by(SimpleAgentChatMessage.turn_index, SimpleAgentChatMessage.created_at)
        )
    ).scalars().all()

    # Patient-facing SBAR, mirroring routes_nurse_simple.py's own build --
    # only once the session is actually finalised (never a mid-conversation
    # guess), computed at read-time only from already-persisted state, same
    # as the nurse route. None while still ACTIVE/ABANDONED.
    sbar: dict[str, Any] | None = None
    if chat_session.status == "COMPLETED":
        record = (
            await session.execute(
                select(SimpleAgentSessionRecord).where(SimpleAgentSessionRecord.session_id == session_id)
            )
        ).scalars().first()
        if record is not None:
            runtime = get_simple_agent_runtime()
            engine_session = deserialize_session(_record_to_session_dict(record))
            sbar = build_simple_agent_sbar(
                corpus=runtime.corpus,
                session=engine_session,
                matched_esi_levels=chat_session.matched_esi_levels,
            )

    review_info = (await _review_info_by_session(session, [session_id])).get(session_id)
    unread_map = await _unread_from_staff_by_session(session, [session_id])
    follow_up_info = (await _follow_up_info_by_session(session, [session_id])).get(session_id)
    return {
        **_chat_session_summary(chat_session, review_info, unread_map.get(session_id, 0), follow_up_info),
        "sbar": sbar,
        "messages": [
            {
                "turn_index": m.turn_index,
                "sender": m.sender,
                "content": m.content,
                "route": m.route,
                "action": m.action,
                "question_target_id": m.question_target_id,
                # Full Phase B decision snapshot, already durably stored per
                # AGENT turn (see the write side in start/chat above) but
                # never surfaced until now -- exposing it lets the pilot UI
                # show *why* a given question was asked (matched concepts,
                # which protocol atom drove it, etc.) without re-running the
                # engine. `{}` for PATIENT rows (nothing snapshotted there).
                "decision_snapshot": m.decision_snapshot,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }


# Mirrors SimplePilotSbarAccordion.tsx's OPERATOR_SYMBOLS (frontend) --
# kept in sync manually since the PDF is rendered server-side, not via that
# component.
_CITATION_OPERATOR_SYMBOLS = {"EQ": "=", "NEQ": "≠", "GT": ">", "GTE": "≥", "LT": "<", "LTE": "≤"}


def _citation_to_pdf_text(citation: dict[str, Any]) -> str:
    """One ``sbar["citations"]`` entry (see sbar.py's ``_citation_entries`` --
    a dict, not a bare string) rendered as one readable line for the PDF.

    Real bug found and fixed here (2026-08-29): this route used to pass
    ``sbar.get("citations")`` straight into ``SbarPdfData.citations: tuple[str, ...]``
    with no conversion at all -- harmless while citations were bare atom-id
    strings, but citations became ``list[dict]`` on 2026-08-28 (status +
    satisfied_requirements, see sbar.py) and nothing here was updated to
    match. Every pilot PDF export with at least one citation (i.e. almost
    every completed session) has been crashing with
    ``TypeError: unhashable type: 'dict'`` inside ``build_sbar_pdf``'s
    ``dict.fromkeys(data.citations)`` ever since -- confirmed live. Unlike
    ``routes_pdf.py``'s production equivalent (a plain ``str(value)`` on an
    already-string citation), this shape needs real formatting, not just a
    cast.
    """
    text = citation.get("criteria_text") or citation.get("atom_id") or ""
    requirements = citation.get("satisfied_requirements") or []
    if requirements:
        detail = "; ".join(
            f"{req.get('name')} {_CITATION_OPERATOR_SYMBOLS.get(req.get('operator'), req.get('operator'))} "
            f"{req.get('expected_value')} (báo cáo: {req.get('actual_value')})"
            for req in requirements
        )
        text = f"{text} — {detail}" if text else detail
    return text.strip()


@router.get("/sessions/{session_id}/pdf", response_class=StreamingResponse, status_code=status.HTTP_200_OK)
async def export_simple_triage_pdf(
    session_id: str,
    current_user: PatientUserDep,
    session: SessionDep,
) -> StreamingResponse:
    """Download the pilot's own SBAR handoff PDF, reusing production's exact
    PDF engine (`services/sbar_pdf.SbarPdfData`/`build_sbar_pdf` -- a pure,
    stateless function, safe to call directly without touching that file or
    `routes_pdf.py`).

    Deliberately downloadable as soon as the session is COMPLETED (a real
    SBAR exists), *regardless* of nurse-review progress -- the patient asked
    to be able to get this before a nurse has looked at it. What changes is
    only the content: `_map_pilot_review_status`/`reviewer_name` feed
    straight into the PDF's own "TRẠNG THÁI HỒ SƠ" box
    (`services/sbar_pdf.py`'s `_review_label`), so an unreviewed case prints
    "Đang chờ thẩm định" / "Chưa ghi nhận người thẩm định" honestly instead
    of implying a review that hasn't happened.
    """
    _require_enabled()
    chat_session = await _get_owned_chat_session(session_id, current_user.id, session)
    if chat_session.status != "COMPLETED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ca khám chưa hoàn tất, chưa có bản tóm tắt SBAR để xuất.",
        )
    record = (
        await session.execute(select(SimpleAgentSessionRecord).where(SimpleAgentSessionRecord.session_id == session_id))
    ).scalars().first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Thiếu bản ghi trạng thái engine cho phiên này -- dữ liệu không nhất quán.",
        )
    runtime = get_simple_agent_runtime()
    engine_session = deserialize_session(_record_to_session_dict(record))
    sbar = build_simple_agent_sbar(
        corpus=runtime.corpus,
        session=engine_session,
        matched_esi_levels=chat_session.matched_esi_levels,
    )

    profile = None
    if chat_session.profile_id:
        profile = (
            await session.execute(select(EHRProfile).where(EHRProfile.id == chat_session.profile_id))
        ).scalars().first()

    review_info = (await _review_info_by_session(session, [session_id])).get(session_id)
    ai_proposed_esi = min(chat_session.matched_esi_levels) if chat_session.matched_esi_levels else None
    final_esi = review_info["final_esi"] if review_info else None
    review_status = _map_pilot_review_status(review_info)
    # Once the review is terminal, the persisted nurse decision is the
    # authoritative result.  Keep the AI proposal in separate PDF fields so
    # the export proves the transition instead of silently replacing it.
    esi_level = final_esi if review_status in {"APPROVED", "OVERRIDDEN"} else ai_proposed_esi

    pdf_data = SbarPdfData(
        session_id=chat_session.session_id,
        patient_name=profile.full_name if profile else current_user.full_name,
        age=profile.age if profile else None,
        gender=profile.gender if profile else None,
        relationship_type=profile.relationship_type if profile else None,
        created_at=chat_session.started_at,
        chief_complaint=chat_session.initial_message,
        esi_level=esi_level if esi_level in {1, 2, 3, 4, 5} else None,
        review_status=review_status,
        reviewer_name=review_info["reviewer_name"] if review_info else None,
        reviewed_at=review_info["reviewed_at"] if review_info else None,
        situation=str(sbar.get("situation") or "Chưa ghi nhận"),
        background=str(sbar.get("background") or "Chưa ghi nhận"),
        assessment=str(sbar.get("assessment") or "Chưa ghi nhận"),
        recommendation=str(sbar.get("recommendation") or "Chưa ghi nhận"),
        citations=tuple(
            text for citation in (sbar.get("citations") or []) if (text := _citation_to_pdf_text(citation))
        ),
        ai_proposed_esi=ai_proposed_esi if ai_proposed_esi in {1, 2, 3, 4, 5} else None,
        final_esi=final_esi if final_esi in {1, 2, 3, 4, 5} else None,
        decision_type=review_info["decision_type"] if review_info else None,
        decision_reason_code=review_info["decision_reason_code"] if review_info else None,
        decision_note=review_info["decision_note"] if review_info else None,
    )

    try:
        pdf_bytes = await asyncify(build_sbar_pdf)(pdf_data)
    except RuntimeError:
        # NOT 503: handlePilotApiError (frontend) already hardcodes 503 to
        # mean "SIMPLE_AGENT_ENABLED=false" (see _require_enabled above) --
        # reusing it here would silently mislabel a real PDF-engine failure
        # as "pilot disabled" (same class of collision fixed in the turn-
        # processing try/except blocks above this route).
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Máy chủ chưa sẵn sàng để xuất PDF Unicode.",
        ) from None

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Phieu_SBAR_Pilot_{chat_session.session_id[-8:]}.pdf"',
            "Content-Length": str(len(pdf_bytes)),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# -- care-team chat (patient <-> nurse), added on top of the same table -----
#
# Mirrors routes_patient.py's message-to-staff/mark-staff-read/care-team
# triad, but on SimpleAgentChatMessage (channel=CARE_TEAM) instead of the
# real ChatMessage table -- see routes_nurse_simple.py for the nurse-side
# counterpart and .claude/plans/sunny-launching-mitten.md for the full design.


async def _get_owned_chat_session(
    session_id: str, current_user_id: str, session: SessionDep
) -> SimpleAgentChatSession:
    chat_session = (
        await session.execute(
            select(SimpleAgentChatSession).where(
                SimpleAgentChatSession.session_id == session_id,
                SimpleAgentChatSession.patient_id == current_user_id,
            )
        )
    ).scalars().first()
    if chat_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Phiên simple-triage không hợp lệ hoặc không thuộc về bạn.",
        )
    return chat_session


async def _review_status(session_id: str, session: SessionDep) -> str | None:
    review = (
        await session.execute(
            select(SimpleAgentNurseReview).where(SimpleAgentNurseReview.session_id == session_id)
        )
    ).scalars().first()
    return review.review_status if review else None


async def _find_by_client_message_id(
    session_id: str, client_message_id: str | None, session: SessionDep
) -> SimpleAgentChatMessage | None:
    if not client_message_id:
        return None
    return (
        await session.execute(
            select(SimpleAgentChatMessage).where(
                SimpleAgentChatMessage.session_id == session_id,
                SimpleAgentChatMessage.client_message_id == client_message_id,
            )
        )
    ).scalars().first()


async def _staff_conversation(session_id: str, session: SessionDep) -> dict[str, Any]:
    unread = (
        await session.execute(
            select(SimpleAgentChatMessage).where(
                SimpleAgentChatMessage.session_id == session_id,
                SimpleAgentChatMessage.channel == _CARE_TEAM_CHANNEL,
                SimpleAgentChatMessage.sender == "NURSE",
                SimpleAgentChatMessage.read_at.is_(None),
            )
        )
    ).scalars().all()
    return {"session_id": session_id, "unread_from_staff": len(unread)}


@router.post("/chat/{session_id}/message-to-staff", status_code=status.HTTP_201_CREATED)
async def send_message_to_staff(
    session_id: str,
    payload: SendStaffMessageRequest,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    chat_session = await _get_owned_chat_session(session_id, current_user.id, session)
    if chat_session.status != "COMPLETED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chỉ có thể nhắn cho nhân viên y tế sau khi phiên đã kết thúc và đang chờ thẩm định.",
        )
    if await _review_status(session_id, session) == _REVIEW_HANDED_OFF:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã được đóng, không thể nhắn thêm.")

    existing = await _find_by_client_message_id(session_id, payload.client_message_id, session)
    if existing is not None:
        return await _staff_conversation(session_id, session)

    session.add(
        SimpleAgentChatMessage(
            session_id=session_id,
            turn_index=chat_session.turn_count,
            sender="PATIENT",
            content=payload.content,
            channel=_CARE_TEAM_CHANNEL,
            client_message_id=payload.client_message_id,
        )
    )
    await session.commit()
    # Chỉ báo "có thay đổi" -- nội dung thật luôn đọc lại qua REST ở trên, nên
    # mất sự kiện này chỉ làm giao diện chậm cập nhật, không sai dữ liệu.
    bus = get_event_bus()
    await bus.publish(
        simple_case_topic(session_id), EVENT_MESSAGE_CREATED, {"session_id": session_id, "sender": "PATIENT"}
    )
    await bus.publish(
        SIMPLE_STAFF_QUEUE_TOPIC, EVENT_MESSAGE_CREATED, {"session_id": session_id, "sender": "PATIENT"}
    )
    return await _staff_conversation(session_id, session)


@router.post("/chat/{session_id}/mark-staff-read", status_code=status.HTTP_200_OK)
async def mark_staff_messages_read(
    session_id: str,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    await _get_owned_chat_session(session_id, current_user.id, session)
    unread = (
        await session.execute(
            select(SimpleAgentChatMessage).where(
                SimpleAgentChatMessage.session_id == session_id,
                SimpleAgentChatMessage.channel == _CARE_TEAM_CHANNEL,
                SimpleAgentChatMessage.sender == "NURSE",
                SimpleAgentChatMessage.read_at.is_(None),
            )
        )
    ).scalars().all()
    now = get_utc_now()
    for row in unread:
        row.read_at = now
    await session.commit()
    return await _staff_conversation(session_id, session)


@router.get("/chat/{session_id}/care-team", status_code=status.HTTP_200_OK)
async def get_care_team_thread(
    session_id: str,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    await _get_owned_chat_session(session_id, current_user.id, session)
    rows = (
        await session.execute(
            select(SimpleAgentChatMessage)
            .where(
                SimpleAgentChatMessage.session_id == session_id,
                SimpleAgentChatMessage.channel == _CARE_TEAM_CHANNEL,
            )
            .order_by(SimpleAgentChatMessage.created_at)
        )
    ).scalars().all()
    unread = sum(1 for row in rows if row.sender == "NURSE" and row.read_at is None)
    return {
        "session_id": session_id,
        "unread_from_staff": unread,
        "messages": [
            {
                "id": row.id,
                "sender": "patient" if row.sender == "PATIENT" else "staff",
                "content": row.content,
                "created_at": row.created_at.isoformat(),
                "read_at": row.read_at.isoformat() if row.read_at else None,
            }
            for row in rows
        ],
    }


# -- follow-up check-ins ("theo dõi sau kết quả") ------------------------------
#
# After the nurse closes a case the care-team channel closes too. For
# FOLLOW_UP_WINDOW_DAYS the patient can still tell us how they are; see
# src/simple_agent/follow_ups.py for the safety contract.

_FOLLOW_UP_NOT_CLOSED_DETAIL = "Chỉ cập nhật theo dõi được sau khi điều dưỡng đã chốt kết quả của ca này."
_FOLLOW_UP_WINDOW_CLOSED_DETAIL = (
    f"Ca này đã quá {FOLLOW_UP_WINDOW_DAYS} ngày theo dõi. "
    "Nếu bạn có triệu chứng mới, hãy bắt đầu một lần sàng lọc mới; có dấu hiệu nguy hiểm thì gọi 115."
)
_FOLLOW_UP_LIMIT_DETAIL = (
    f"Ca này đã có đủ {MAX_FOLLOW_UPS_PER_CASE} lần cập nhật. "
    "Nếu tình trạng thay đổi, hãy bắt đầu một lần sàng lọc mới."
)


async def _follow_ups_of(session_id: str, session: SessionDep) -> list[SimpleAgentFollowUp]:
    return list(
        (
            await session.execute(
                select(SimpleAgentFollowUp)
                .where(SimpleAgentFollowUp.session_id == session_id)
                .order_by(SimpleAgentFollowUp.created_at.desc())
            )
        ).scalars().all()
    )


async def _existing_follow_up(
    session_id: str, client_message_id: str | None, session: SessionDep
) -> SimpleAgentFollowUp | None:
    if not client_message_id:
        return None
    return (
        await session.execute(
            select(SimpleAgentFollowUp).where(
                SimpleAgentFollowUp.session_id == session_id,
                SimpleAgentFollowUp.client_message_id == client_message_id,
            )
        )
    ).scalars().first()


def _follow_up_outcome(row: SimpleAgentFollowUp, *, replayed: bool) -> dict[str, Any]:
    signal = signal_of(row)
    return {
        "follow_up": follow_up_to_dict(row),
        "replayed": replayed,
        "next_step": next_step_for(row.status, signal),
        "safety_alert": {"rule_id": signal.rule_id, "kind": signal.kind, "label": signal.label} if signal else None,
        "safety_message": follow_up_safety_message(signal) if signal else None,
    }


@router.get("/sessions/{session_id}/follow-ups", status_code=status.HTTP_200_OK)
async def list_follow_ups(
    session_id: str,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """The patient's own check-ins on one case, newest first, plus the window."""
    _require_enabled()
    await _get_owned_chat_session(session_id, current_user.id, session)
    rows = await _follow_ups_of(session_id, session)
    review_info = (await _review_info_by_session(session, [session_id])).get(session_id)
    block = _follow_up_block(review_info, {"count": len(rows), "last_at": None, "last_status": None})
    return {
        "session_id": session_id,
        "open": block["follow_up_open"],
        "closes_at": block["follow_up_closes_at"],
        "window_days": FOLLOW_UP_WINDOW_DAYS,
        "follow_ups": [follow_up_to_dict(row) for row in rows],
    }


@router.post("/sessions/{session_id}/follow-ups", status_code=status.HTTP_201_CREATED)
async def submit_follow_up(
    session_id: str,
    payload: SubmitFollowUpRequest,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Record one check-in. The note is screened before anything is stored.

    Never changes the nurse's ESI or the review; the event goes to the staff
    feed so the case detail shows it, and a flagged note says so on the wire.
    A retry with the same ``client_message_id`` returns the recorded check-in.
    """
    _require_enabled()
    chat_session = await _get_owned_chat_session(session_id, current_user.id, session)

    existing = await _existing_follow_up(session_id, payload.client_message_id, session)
    if existing is not None:
        return _follow_up_outcome(existing, replayed=True)

    review_info = (await _review_info_by_session(session, [session_id])).get(session_id)
    if chat_session.status != "COMPLETED" or not review_info or review_info["review_status"] != _REVIEW_HANDED_OFF:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_FOLLOW_UP_NOT_CLOSED_DETAIL)
    count = len(await _follow_ups_of(session_id, session))
    if count >= MAX_FOLLOW_UPS_PER_CASE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_FOLLOW_UP_LIMIT_DETAIL)
    if not _follow_up_block(review_info, {"count": count, "last_at": None, "last_status": None})["follow_up_open"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_FOLLOW_UP_WINDOW_CLOSED_DETAIL)

    # Deterministic screen first, on the raw note -- same contract as a turn.
    signal = screen_patient_message(payload.note) if payload.note else None
    row = SimpleAgentFollowUp(
        session_id=session_id,
        patient_id=current_user.id,
        status=payload.status,
        care_setting=payload.care_setting,
        note=payload.note,
        safety_rule_id=signal.rule_id if signal else None,
        safety_kind=signal.kind if signal else None,
        safety_label=signal.label if signal else None,
        client_message_id=payload.client_message_id,
    )
    session.add(row)
    event = record_case_event(
        session,
        session_id=session_id,
        event_type=FOLLOW_UP_RECORDED,
        actor_type="PATIENT",
        actor_id=current_user.id,
        payload={
            "follow_up_id": row.id,
            "status": payload.status,
            "care_setting": payload.care_setting,
            "follow_up_flagged": signal is not None,
            "safety_rule_id": signal.rule_id if signal else None,
        },
    )
    try:
        await session.commit()
    except IntegrityError:
        # A concurrent retry of the same submission won the unique index.
        await session.rollback()
        winner = await _existing_follow_up(session_id, payload.client_message_id, session)
        if winner is None:
            raise
        return _follow_up_outcome(winner, replayed=True)
    await announce_case_events([event])
    return _follow_up_outcome(row, replayed=False)

