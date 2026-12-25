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

Safety contract of a turn (ADR-0002, plan P0-05; replaces ADR-0001 D1):

1. the deterministic emergency screen runs on the raw text first -- before the
   database is read and before any model;
2. a hit is answered without the model: the fixed guidance, with the message,
   the flag, the review row and the event committed in one transaction and
   announced to the nurse queue after the commit. The AI interview of a
   flagged case is then held: later messages are screened, recorded for staff
   and answered with a fixed reply that says where the case is, never with a
   model question;
3. if that transaction fails, the patient still gets HTTP 200 with the
   guidance, which then says the handoff is not confirmed
   (``handoff_confirmed: false``, ``turn_recorded: false``) -- never an error
   card in place of the 115 instruction;
4. an unflagged turn runs the model, bounded by
   ``simple_agent_turn_timeout_seconds``; if it fails nothing is stored, and
   the patient gets 502 and can retry;
5. next to that turn, one small model call reads the message for danger the
   screen has no phrase for (ADR-0004). It can only raise: a danger it finds
   drops the turn and takes the message through 2. and 3. as if the screen had
   caught it. Anything else changes nothing the patient sees, and the stored
   turn says whether the reading took place;
6. a client-minted ``client_message_id`` makes every send idempotent: a retry
   returns the turn already recorded, never a second case or a second turn.
"""

from __future__ import annotations

import asyncio
import io
import logging
import uuid
from datetime import timedelta
from typing import Any, Literal

from asyncer import asyncify
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from src.agents.simple_agent_runtime import SimpleAgentRuntime, get_simple_agent_runtime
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
from src.services.simple_alert_lifecycle import RecordedSignal, case_alert, record_signal, seen_at
from src.services.simple_decision_record import (
    Conclusion,
    conclude,
    latest_decision_record,
    render_handoff,
    stage_decision_record,
)
from src.services.simple_nurse_dashboard import esi_from_matched_levels
from src.services.simple_profile_review import Card, ProfileChoice, read_card
from src.simple_agent.case_events import (
    AI_PROPOSAL_RECORDED,
    CASE_FLAGGED,
    FOLLOW_UP_RECORDED,
    INSUFFICIENT_EVIDENCE_RECORDED,
    PATIENT_VISIBLE_EVENTS,
    announce_case_events,
    record_case_event,
)
from src.simple_agent.danger_reader import DangerReading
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
from src.simple_agent.patient_view import patient_decision, patient_reply
from src.simple_agent.persistence import deserialize_session, serialize_session
from src.simple_agent.realtime import (
    EVENT_MESSAGE_CREATED,
    SIMPLE_STAFF_QUEUE_TOPIC,
    get_event_bus,
    simple_case_topic,
)
from src.simple_agent.session import Session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/simple-triage", tags=["Simple Agent Triage"])

_TURN_FAILED_DETAIL = (
    "Không thể xử lý lượt hội thoại này do lỗi kết nối tới dịch vụ AI. Vui lòng thử gửi lại. "
    "Nếu đang có dấu hiệu nguy kịch, hãy gọi cấp cứu 115 ngay."
)
_TURN_IN_PROGRESS_DETAIL = "Tin nhắn này đang được xử lý. Vui lòng đợi giây lát rồi tải lại phiên."

# Fixed replies of the alert path (ADR-0002). No model writes or rewrites them,
# and each clause is true when it is shown: a reply that says the message was
# recorded for staff is only built for a turn committed with its case.
_ALERT_NOTE_INTERVIEW = (
    "Trợ lý tạm dừng các câu hỏi để nhân viên y tế xem ca của bạn trước. "
    "Bạn vẫn có thể nhắn thêm mô tả tại đây, tin nhắn sẽ được ghi lại cho nhân viên y tế."
)
_ALERT_NOTE_COMPLETED = "Tin nhắn này đã được ghi lại để nhân viên y tế xem cùng ca của bạn."
_PENDING_NOTE = "Tin nhắn này đang được xử lý. Vui lòng tải lại phiên sau giây lát."
_CLOSED_CASE_NOTE = (
    "Ca này đã được điều dưỡng xử lý và đóng lại, nên tin nhắn mới không được chuyển cho nhân viên y tế. "
    "Nếu cần được hỗ trợ tiếp, hãy bắt đầu một phiên mới."
)
_CLOSED_HOLD_MESSAGE = (
    "Ca này đã được điều dưỡng xử lý và đóng lại, nên tin nhắn mới không được theo dõi. "
    "Nếu tình trạng thay đổi hoặc nặng lên, hãy gọi cấp cứu 115 ngay hoặc bắt đầu một phiên mới."
)
_ALERT_REASON = "EMERGENCY_SCREEN_ALERT"
_ALERT_UNRECORDED_REASON = "EMERGENCY_SCREEN_ALERT_UNRECORDED"
_HOLD_REASON = "INTERVIEW_HELD_FOR_STAFF"
_CLOSED_CASE_REASON = "CASE_CLOSED_SAFETY_NOTICE"
_PENDING_REASON = "TURN_IN_PROGRESS_SAFETY_NOTICE"
# The model answered a case that staff closed, or a flag reached, meanwhile (T15).
_SUPERSEDED_REASON = "CASE_CHANGED_DURING_TURN"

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
    profile_review: ProfileChoice | None = None
    # Minted by the client once per outgoing message and reused on every
    # retry of that same message: the server's idempotency key.
    client_message_id: str | None = Field(default=None, min_length=8, max_length=64)

    @model_validator(mode="before")
    @classmethod
    def _ignore_review_for_emergency(cls, data: Any) -> Any:
        # Even a malformed review token from an old client must not introduce
        # a new validation barrier for an otherwise valid urgent message.
        if isinstance(data, dict) and "profile_review" in data:
            message = data.get("message")
            if isinstance(message, str) and len(message) <= _MAX_MESSAGE_LENGTH and screen_patient_message(message):
                return {**data, "profile_review": None}
        return data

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
        "staff_resource_count": record.staff_resource_count,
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
    record.staff_resource_count = data.get("staff_resource_count")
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


def _fixed_reply(
    engine: Session,
    message: str,
    *,
    reason: str,
    signal: EmergencySignal | None,
    handoff_confirmed: bool,
    turn_recorded: bool,
    degraded: bool = False,
) -> dict[str, Any]:
    """A reply of the alert path, shaped like an agent turn.

    Every field the patient UI validates is present, so the conversation
    renders as usual. ``handoff_confirmed`` says whether the case is with
    staff; ``turn_recorded`` whether this message and reply are stored in the
    case -- when they are not, the client shows the reply itself (plan P0-05).
    """
    decision: dict[str, Any] = {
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
        "handoff_confirmed": handoff_confirmed,
        "turn_recorded": turn_recorded,
        "degraded": degraded,
    }
    if signal is not None:
        decision["safety_alert"] = signal.as_dict()
    return {"message": message, "decision": decision}


def _unrecorded_alert(signal: EmergencySignal) -> dict[str, Any]:
    """The guidance when the flagged message could not be stored: act now, nothing is confirmed."""
    return _fixed_reply(
        Session(),
        emergency_guidance(signal, handoff_recorded=False),
        reason=_ALERT_UNRECORDED_REASON,
        signal=signal,
        handoff_confirmed=False,
        turn_recorded=False,
        degraded=True,
    )


def _closed_case_alert(signal: EmergencySignal, engine: Session, *, turn_recorded: bool) -> dict[str, Any]:
    """A flagged message on a case the nurse has closed: act now, do not wait (plan T19)."""
    return _fixed_reply(
        engine,
        f"{follow_up_safety_message(signal)}\n\n{_CLOSED_CASE_NOTE}",
        reason=_CLOSED_CASE_REASON,
        signal=signal,
        handoff_confirmed=False,
        turn_recorded=turn_recorded,
    )


def _hold_message(chat_session: SimpleAgentChatSession, review: SimpleAgentNurseReview | None) -> str:
    """The reply to a message on a held case, saying truthfully where the case is (plan §7.3).

    Measured against the case's current alert (plan §4.2): a claim or an
    acknowledgement from before the latest alert does not say it was seen.
    """
    claimed = review is not None and review.claimed_at is not None
    if seen_at(chat_session, review) is None:
        where = (
            "Điều dưỡng đang phụ trách ca của bạn nhưng chưa xác nhận đã thấy cảnh báo mới nhất."
            if claimed
            else "Ca của bạn đang chờ điều dưỡng trực tiếp nhận."
        )
    elif claimed:
        where = "Điều dưỡng đã nhận ca của bạn."
    else:
        where = "Điều dưỡng trực đã thấy cảnh báo của ca này."
    return (
        f"Tin nhắn của bạn đã được ghi lại cho nhân viên y tế. {where} "
        "Nếu tình trạng nặng lên hoặc bạn không chắc, hãy gọi cấp cứu 115 ngay, đừng chờ phản hồi trên ứng dụng."
    )


async def _case_handoff(
    session: SessionDep, chat_session: SimpleAgentChatSession, record: SimpleAgentSessionRecord
) -> dict[str, Any]:
    """The case's handoff from its decision record, with the live alert (plan P0-07)."""
    return render_handoff(
        chat=chat_session,
        record=await latest_decision_record(session, chat_session.session_id),
        engine_session=deserialize_session(_record_to_session_dict(record)),
        corpus=get_simple_agent_runtime().corpus,
        alert=case_alert(chat_session, await _review_row(chat_session.session_id, session)),
    )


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
    session: SessionDep,
    chat_session: SimpleAgentChatSession,
    signal: EmergencySignal,
    review: SimpleAgentNurseReview | None,
    turn_index: int,
) -> SimpleAgentCaseEvent:
    """Give a flagged message its alert and its ``CASE_FLAGGED`` event (plan §4.2).

    Every flagged message is an event: one that joins an alert nobody has
    seen yet still changes the id a nurse must acknowledge.
    """
    recorded: RecordedSignal = record_signal(chat_session, signal, review, now=get_utc_now())
    session.add(chat_session)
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
            **recorded.event_payload(),
        },
    )


async def _finish_model_turn(
    session: SessionDep, result: dict[str, Any], record: SimpleAgentSessionRecord,
    runtime: SimpleAgentRuntime, card: Card | None, choice: dict[str, str] | None,
) -> Conclusion | None:
    """Validate the read set before committing a turn, including its immutable handoff."""
    session_id = record.session_id
    if card is not None:
        try:
            current = await read_card(session, card.owner, card.profile_id, lock=True)
            if current.revision != card.revision:
                raise current.request_review(changed=True)
        except Exception:
            runtime.discard_session(session_id)
            raise
    record.profile_review = choice
    if choice:
        result["decision"]["profile_review"] = choice
    engine = runtime.export_session(session_id)
    _apply_session_dict_to_record(record, serialize_session(engine))
    snapshot = deserialize_session(_record_to_session_dict(record))
    snapshot.reviewed_profile = engine.active_profile
    # A warm worker has no need to retain these transient health fields.
    engine.reviewed_profile = None
    return _conclude(result, snapshot, runtime.corpus, session_id)


def _conclude(result: dict[str, Any], snapshot: Session, corpus: Any, session_id: str) -> Conclusion | None:
    return conclude(result=result, engine_session=snapshot, corpus=corpus, session_id=session_id)


async def _stage_outcome(
    session: SessionDep,
    chat_session: SimpleAgentChatSession,
    result: dict[str, Any],
    conclusion: Conclusion | None,
) -> list[SimpleAgentCaseEvent]:
    decision = result["decision"]
    if decision.get("action") not in _TERMINAL_ACTIONS:
        return []
    await session.flush()
    await _ensure_review_row(session, chat_session.session_id)
    verification: dict[str, Any] = {}
    if conclusion is not None:
        stored = await stage_decision_record(session, chat_session.session_id, conclusion)
        verification = {
            "decision_record_version": stored.version,
            "verification": conclusion.verification_status,
        }
        if conclusion.withheld_esi is not None:
            verification.update(withheld_esi=conclusion.withheld_esi, verification_problems=list(conclusion.problems))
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
                **verification,
            },
        )
    ]


async def _record_turn_without_model(
    session: SessionDep,
    *,
    chat_session: SimpleAgentChatSession,
    record: SimpleAgentSessionRecord,
    engine_before: Session,
    patient_row: SimpleAgentChatMessage,
    turn_index: int,
    reply: dict[str, Any],
    flag: EmergencySignal | None,
    review: SimpleAgentNurseReview | None,
) -> list[SimpleAgentCaseEvent]:
    """Commit a turn of the alert path: message, fixed reply, engine state and flag, at once.

    The engine state remembers both sides, so the transcript and the state
    agree; nothing here calls the runtime. Returns the events to announce
    once the caller has the commit.
    """
    engine = _engine_with_patient_message(engine_before, patient_row.content)
    engine.remember_turn("agent", reply["message"])
    _apply_session_dict_to_record(record, serialize_session(engine))
    chat_session.turn_count += 1
    chat_session.last_activity_at = get_utc_now()
    session.add_all([chat_session, record, patient_row])
    session.add(_agent_row(session_id=chat_session.session_id, turn_index=turn_index, result=reply))
    events = [await _stage_flag(session, chat_session, flag, review, turn_index=turn_index)] if flag else []
    await session.commit()
    return events


async def _reply_if_case_changed(
    session: SessionDep, chat_session: SimpleAgentChatSession, record: SimpleAgentSessionRecord
) -> tuple[dict[str, Any], SimpleAgentNurseReview | None] | None:
    """The reply a case now calls for, if it changed while the model answered (T15).

    A model turn runs without holding the case. A nurse who closed it
    meanwhile has the last word, and a case flagged meanwhile is held for
    staff: the model's answer is then not this case's to give. The case is
    read again under a row lock (Postgres; SQLite has none), so a decision
    either commits before this check and wins, or waits for this turn's
    commit. None when the case is as the turn found it.
    """
    await session.refresh(chat_session, with_for_update=True)
    review = (
        await session.execute(
            select(SimpleAgentNurseReview)
            .where(SimpleAgentNurseReview.session_id == chat_session.session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalars().first()
    engine = deserialize_session(_record_to_session_dict(record))
    if review is not None and review.review_status == _REVIEW_HANDED_OFF:
        reply = _fixed_reply(
            engine, _CLOSED_HOLD_MESSAGE, reason=_SUPERSEDED_REASON, signal=None,
            handoff_confirmed=False, turn_recorded=True,
        )
        return reply, review
    if chat_session.attention_required:
        reply = _fixed_reply(
            engine, _hold_message(chat_session, review), reason=_SUPERSEDED_REASON, signal=None,
            handoff_confirmed=True, turn_recorded=True,
        )
        return reply, review
    return None


async def _announce_quietly(events: list[SimpleAgentCaseEvent], *, patient_id: str) -> None:
    """Announce committed events; a bus failure must not turn a recorded alert into an error.

    The event table is the source of truth (ADR-0001 D7): clients resync over
    REST, so a lost announcement only delays the screen.
    """
    try:
        await announce_case_events(events, patient_id=patient_id)
    except Exception:
        logger.exception("simple_agent: committed case events could not be announced")


async def _rollback_quietly(session: SessionDep) -> None:
    try:
        await session.rollback()
    except Exception:
        logger.exception("simple_agent: rollback after a failed alert transaction failed too")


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
    pending = _fixed_reply(
        Session(),
        f"{emergency_guidance(signal, handoff_recorded=False)}\n\n{_PENDING_NOTE}",
        reason=_PENDING_REASON,
        signal=signal,
        handoff_confirmed=False,
        turn_recorded=False,
    )
    return {"session_id": chat_session.session_id, "replayed": True, **pending}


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
            select(SimpleAgentNurseReview, User, SimpleAgentChatSession)
            .join(SimpleAgentChatSession, SimpleAgentChatSession.session_id == SimpleAgentNurseReview.session_id)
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
            # A human has seen the case's CURRENT alert (plan §4.2): an
            # acknowledgement naming it, or a claim or decision since it was
            # raised. One given for an earlier alert does not count.
            "acknowledged_at": seen_at(chat, review),
        }
        for review, user, chat in rows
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


class _DangerFoundError(Exception):
    """The second reading found danger: the message starts over on the alert path."""

    def __init__(self, signal: EmergencySignal) -> None:
        super().__init__(signal.rule_id)
        self.signal = signal


async def _model_turn(
    runtime: SimpleAgentRuntime, session_id: str, message: str, *, restore: Session | None, question: str | None = None
) -> dict[str, Any]:
    """The agent's answer to a message the screen left quiet, unless ``_DangerFoundError`` (ADR-0004).

    The turn and the second reading start together, so the reading adds no
    wait to an ordinary turn, and a danger is answered without waiting for the
    agent. A turn that fails still waits for its reading: the alert must not be
    lost with it.
    """
    turn = asyncio.create_task(runtime.process_turn(session_id, message, restore=restore))
    try:
        reading: DangerReading = await runtime.read_danger(message, question=question)
        if reading.signal is not None:
            raise _DangerFoundError(reading.signal)
        try:
            result = await turn
        except Exception:
            logger.exception("simple_agent: the model turn failed | session=%s", session_id)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_TURN_FAILED_DETAIL) from None
    finally:
        # Dropped or already over; a dropped turn leaves no hot session behind.
        turn.cancel()
        await asyncio.gather(turn, return_exceptions=True)
    result["decision"]["danger_reading"] = reading.as_dict()
    return result


def _last_agent_message(record: SimpleAgentSessionRecord) -> str | None:
    """What the patient is answering, as the second reading is told."""
    speaker, text = record.history[-1] if record.history else ("", "")
    return text if speaker == "agent" else None


async def _start_once(
    payload: StartSimpleTriageRequest, current_user: User, session: SessionDep, signal: EmergencySignal | None
) -> dict[str, Any]:
    runtime = get_simple_agent_runtime()
    initial_session = None
    card = None
    choice = None
    profile_id = payload.profile_id or None
    if profile_id and signal is not None:
        # A missing or stale selection must never block emergency guidance.
        profile_id = (await session.execute(select(EHRProfile.id).where(
            EHRProfile.id == profile_id, EHRProfile.user_id == current_user.id,
        ))).scalar_one_or_none()
    elif profile_id:
        card = await read_card(session, current_user.id, profile_id)
        initial_session = Session()
        choice = card.apply(initial_session, None, payload.profile_review)
    session_id = str(uuid.uuid4())
    stamp = _release_stamp(runtime)
    chat_session = SimpleAgentChatSession(
        session_id=session_id,
        patient_id=current_user.id,
        initial_message=payload.message,
        profile_id=profile_id,
        start_submission_id=payload.client_message_id,
        corpus_release_id=stamp["release_id"] if stamp else None,
        corpus_checksum=stamp["checksum"] if stamp else None,
    )
    patient_row = _patient_row(
        session_id=session_id, turn_index=0, message=payload.message, client_message_id=payload.client_message_id
    )
    record = SimpleAgentSessionRecord(session_id=session_id, patient_id=current_user.id)

    if signal is not None:
        # Flagged opening (ADR-0002): the case, the flag, the review row, the
        # opening and the fixed reply commit together, then the nurse queue
        # hears about it. The model is never called: the alert cannot wait on
        # it, and the AI interview of a flagged case stays held.
        reply = _fixed_reply(
            initial_session or Session(),
            f"{emergency_guidance(signal)}\n\n{_ALERT_NOTE_INTERVIEW}",
            reason=_ALERT_REASON,
            signal=signal,
            handoff_confirmed=True,
            turn_recorded=True,
        )
        events = await _record_turn_without_model(
            session,
            chat_session=chat_session,
            record=record,
            engine_before=initial_session or Session(),
            patient_row=patient_row,
            turn_index=0,
            reply=reply,
            flag=signal,
            review=None,
        )
        await _announce_quietly(events, patient_id=current_user.id)
        return {"session_id": session_id, **reply}

    # Nothing is persisted before the model answers, so a failed opening is
    # safe to retry with the same client_message_id.
    result = await _model_turn(runtime, session_id, payload.message, restore=initial_session)
    _stamp_result(result, stamp)
    conclusion = await _finish_model_turn(session, result, record, runtime, card, choice)
    _apply_turn_outcome_to_chat_session(chat_session, result)
    session.add_all([record, chat_session, patient_row])
    session.add(_agent_row(session_id=session_id, turn_index=0, result=result))
    events = await _stage_outcome(session, chat_session, result, conclusion)
    try:
        await session.commit()
    except IntegrityError:
        runtime.discard_session(session_id)
        raise
    await announce_case_events(events, patient_id=current_user.id)
    return {"session_id": session_id, **result}


@router.post("/start", status_code=status.HTTP_200_OK)
async def start_simple_triage(
    payload: StartSimpleTriageRequest,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    # Screened before anything can fail: a database outage must not stand
    # between a flagged message and its guidance (plan P0-05).
    signal = screen_patient_message(payload.message)
    try:
        return await _start_reply(payload, current_user, session, signal)
    except _DangerFoundError as found:
        return await _start_reply(payload, current_user, session, found.signal)


async def _start_reply(
    payload: StartSimpleTriageRequest, current_user: User, session: SessionDep, signal: EmergencySignal | None
) -> dict[str, Any]:
    """The reply to an opening; one that is flagged always gets its guidance."""
    # Every reply leaves through patient_reply: the stored snapshot keeps the
    # trace, the patient's client gets the allowlist (plan §7.1).
    try:
        return patient_reply(await _start_idempotent(payload, current_user, session, signal))
    except HTTPException:
        raise
    except Exception:
        if signal is None:
            raise
        logger.exception("simple_agent /start: a flagged opening could not be recorded")
        await _rollback_quietly(session)
        # No case exists, so there is no session to open.
        return patient_reply({"session_id": None, **_unrecorded_alert(signal)})


async def _start_idempotent(
    payload: StartSimpleTriageRequest, current_user: User, session: SessionDep, signal: EmergencySignal | None
) -> dict[str, Any]:
    submission_id = payload.client_message_id
    if not submission_id:
        return await _start_once(payload, current_user, session, signal)

    async with _turn_locks.hold(("start", current_user.id, submission_id)):
        existing = await _find_started_session(session, current_user.id, submission_id)
        if existing is not None:
            return await _replay_turn(session, existing, turn_index=0)
        try:
            return await _start_once(payload, current_user, session, signal)
        except IntegrityError:
            # Another worker committed the same submission first.
            await session.rollback()
            existing = await _find_started_session(session, current_user.id, submission_id)
            if existing is None:
                raise
            return await _replay_turn(session, existing, turn_index=0)


async def _continue_once(
    session_id: str,
    payload: SimpleTriageMessageRequest,
    current_user: User,
    session: SessionDep,
    signal: EmergencySignal | None,
) -> dict[str, Any]:
    # Each row is read as it is now, also when a second reading starts the
    # message over: the case may have changed while the model answered.
    chat_session = await _get_owned_chat_session(session_id, current_user.id, session)
    if payload.client_message_id:
        prior = await _find_patient_turn(session, session_id, payload.client_message_id)
        if prior is not None:
            return await _replay_turn(session, chat_session, prior.turn_index)
    completed = chat_session.status == "COMPLETED"
    if completed and signal is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phiên này đã kết thúc. Vui lòng bắt đầu phiên mới nếu cần hỏi thêm.",
        )
    review = (
        await session.execute(
            select(SimpleAgentNurseReview)
            .where(SimpleAgentNurseReview.session_id == session_id)
            .execution_options(populate_existing=True)
        )
    ).scalars().first()
    closed = review is not None and review.review_status == _REVIEW_HANDED_OFF
    if completed and closed and signal is not None:
        # A message that slipped past the end of a closed case still gets the
        # guidance (plan §4.2), without pretending the old case reopened.
        return {"session_id": session_id, **_closed_case_alert(signal, Session(), turn_recorded=False)}

    record = (
        await session.execute(
            select(SimpleAgentSessionRecord)
            .where(SimpleAgentSessionRecord.session_id == session_id)
            .execution_options(populate_existing=True)
        )
    ).scalars().first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Thiếu bản ghi trạng thái engine cho phiên này -- dữ liệu không nhất quán.",
        )

    runtime = get_simple_agent_runtime()
    turn_index = chat_session.turn_count
    patient_row = _patient_row(
        session_id=session_id, turn_index=turn_index, message=payload.message,
        client_message_id=payload.client_message_id,
    )

    if signal is not None or chat_session.attention_required or completed or closed:
        # The alert path (ADR-0002): a flagged message, or any message on a
        # flagged case, is answered and recorded without the model. A closed
        # case -- also one a nurse closed before the interview ended -- keeps
        # its transcript but routes nothing to staff. A hot copy
        # predating this turn must not answer a later one; dropped first, so
        # nothing after the commit can fail.
        runtime.discard_session(session_id)
        engine_before = deserialize_session(_record_to_session_dict(record))
        flag: EmergencySignal | None = None
        if closed:
            reply = (
                _closed_case_alert(signal, engine_before, turn_recorded=True)
                if signal is not None
                else _fixed_reply(
                    engine_before, _CLOSED_HOLD_MESSAGE, reason=_HOLD_REASON, signal=None,
                    handoff_confirmed=False, turn_recorded=True,
                )
            )
        elif signal is not None:
            note = _ALERT_NOTE_COMPLETED if completed else _ALERT_NOTE_INTERVIEW
            reply = _fixed_reply(
                engine_before, f"{emergency_guidance(signal)}\n\n{note}", reason=_ALERT_REASON, signal=signal,
                handoff_confirmed=True, turn_recorded=True,
            )
            flag = signal
        else:
            reply = _fixed_reply(
                engine_before, _hold_message(chat_session, review), reason=_HOLD_REASON, signal=None,
                handoff_confirmed=True, turn_recorded=True,
            )
        events = await _record_turn_without_model(
            session,
            chat_session=chat_session,
            record=record,
            engine_before=engine_before,
            patient_row=patient_row,
            turn_index=turn_index,
            reply=reply,
            flag=flag,
            review=review,
        )
        await _announce_quietly(events, patient_id=current_user.id)
        return {"session_id": session_id, **reply}

    card = None
    choice = None
    restore = None
    unlinked = False
    if chat_session.profile_id:
        # Even a warm worker may have an obsolete card or a newer consent
        # decision on another worker. Start with the last committed state.
        restore = deserialize_session(_record_to_session_dict(record))
        try:
            card = await read_card(session, current_user.id, chat_session.profile_id)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # A dependent may be removed between turns. Never fall back to
            # the primary card or strand the patient in the interview.
            restore.card_gender = restore.card_relationship = None
            restore.confirmation_offered = False
            if "SELF" in restore.parked_subjects:
                restore.parked_subjects["SELF"]["confirmation_offered"] = False
            unlinked = True
        else:
            choice = card.apply(restore, record.profile_review, payload.profile_review)
    elif not runtime.has_hot_session(session_id):
        restore = deserialize_session(_record_to_session_dict(record))
    stamp = _release_stamp(runtime)
    result = await _model_turn(
        runtime, session_id, payload.message, restore=restore, question=_last_agent_message(record)
    )

    changed = await _reply_if_case_changed(session, chat_session, record)
    if changed is not None:
        # The model's answer, its state and any conclusion are dropped; the
        # stored state stays as the turn found it, plus this exchange. The
        # turn takes the next index as the case now stands: the change may
        # have come with turns of its own (another worker's flagged message).
        runtime.discard_session(session_id)
        reply, review = changed
        patient_row.turn_index = chat_session.turn_count
        events = await _record_turn_without_model(
            session,
            chat_session=chat_session,
            record=record,
            engine_before=deserialize_session(_record_to_session_dict(record)),
            patient_row=patient_row,
            turn_index=chat_session.turn_count,
            reply=reply,
            flag=None,
            review=review,
        )
        await _announce_quietly(events, patient_id=current_user.id)
        return {"session_id": session_id, **reply}

    if unlinked:
        chat_session.profile_id = None
    _stamp_result(result, stamp)
    conclusion = await _finish_model_turn(session, result, record, runtime, card, choice)
    _apply_turn_outcome_to_chat_session(chat_session, result)
    session.add_all([record, chat_session, patient_row])
    session.add(_agent_row(session_id=session_id, turn_index=turn_index, result=result))
    events = await _stage_outcome(session, chat_session, result, conclusion)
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
    signal = screen_patient_message(payload.message)
    try:
        return await _continue_reply(session_id, payload, current_user, session, signal)
    except _DangerFoundError as found:
        return await _continue_reply(session_id, payload, current_user, session, found.signal)


async def _continue_reply(
    session_id: str,
    payload: SimpleTriageMessageRequest,
    current_user: User,
    session: SessionDep,
    signal: EmergencySignal | None,
) -> dict[str, Any]:
    """The reply to a later message; one that is flagged always gets its guidance."""
    try:
        # One turn at a time per case in this process: turn_index stays unique
        # and a retried client_message_id waits, then replays.
        async with _turn_locks.hold(("chat", session_id)):
            return patient_reply(await _continue_once(session_id, payload, current_user, session, signal))
    except HTTPException:
        raise
    except Exception:
        if signal is None:
            raise
        logger.exception("simple_agent /chat: a flagged message could not be recorded | session=%s", session_id)
        await _rollback_quietly(session)
        return patient_reply({"session_id": session_id, **_unrecorded_alert(signal)})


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

    # Patient-facing SBAR, the same handoff as the nurse's -- only once the
    # session is actually finalised (never a mid-conversation guess), read
    # from the case's decision record (plan P0-07). None while still
    # ACTIVE/ABANDONED.
    sbar: dict[str, Any] | None = None
    profile_action = None
    if chat_session.status == "COMPLETED" or chat_session.profile_id:
        record = (
            await session.execute(
                select(SimpleAgentSessionRecord).where(SimpleAgentSessionRecord.session_id == session_id)
            )
        ).scalars().first()
        if record is not None and record.profile_review:
            profile_action = record.profile_review.get("action")
        if record is not None and chat_session.status == "COMPLETED":
            sbar = await _case_handoff(session, chat_session, record)

    review_info = (await _review_info_by_session(session, [session_id])).get(session_id)
    unread_map = await _unread_from_staff_by_session(session, [session_id])
    follow_up_info = (await _follow_up_info_by_session(session, [session_id])).get(session_id)
    return {
        **_chat_session_summary(chat_session, review_info, unread_map.get(session_id, 0), follow_up_info),
        "profile_review_action": profile_action,
        "sbar": sbar,
        "messages": [
            {
                "turn_index": m.turn_index,
                "sender": m.sender,
                "content": m.content,
                "route": m.route,
                "action": m.action,
                "question_target_id": m.question_target_id,
                # The patient's view of the stored decision (patient_view.py):
                # what the pilot UI draws -- the question, what was recorded,
                # the proposal in words -- without the tool calls, retrieval
                # query or reason notes the stored snapshot keeps for audit.
                # `{}` for PATIENT rows (nothing snapshotted there).
                "decision_snapshot": patient_decision(m.decision_snapshot),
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
    sbar = await _case_handoff(session, chat_session, record)

    profile = None
    if chat_session.profile_id:
        profile = (
            await session.execute(select(EHRProfile).where(
                EHRProfile.id == chat_session.profile_id, EHRProfile.user_id == current_user.id,
            ))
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
        record_note=(sbar.get("record") or {}).get("note"),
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
            select(SimpleAgentChatSession)
            .where(
                SimpleAgentChatSession.session_id == session_id,
                SimpleAgentChatSession.patient_id == current_user_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalars().first()
    if chat_session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Phiên simple-triage không hợp lệ hoặc không thuộc về bạn.",
        )
    return chat_session


async def _review_row(session_id: str, session: SessionDep) -> SimpleAgentNurseReview | None:
    return (
        await session.execute(
            select(SimpleAgentNurseReview).where(SimpleAgentNurseReview.session_id == session_id)
        )
    ).scalars().first()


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


def _staff_message_safety(
    signal: EmergencySignal | None, message: str | None, *, recorded: bool, handoff_confirmed: bool
) -> dict[str, Any]:
    """What the patient is told about a message to staff, flagged or not (plan P0-05)."""
    return {
        "safety_alert": signal.as_dict() if signal is not None else None,
        "safety_message": message,
        "message_recorded": recorded,
        "handoff_confirmed": handoff_confirmed,
    }


def _staff_message_not_delivered(session_id: str, signal: EmergencySignal, message: str) -> JSONResponse:
    """A flagged message that could not be delivered: the guidance, never a bare error."""
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "session_id": session_id,
            "unread_from_staff": None,
            **_staff_message_safety(signal, message, recorded=False, handoff_confirmed=False),
        },
    )


@router.post("/chat/{session_id}/message-to-staff", status_code=status.HTTP_201_CREATED, response_model=None)
async def send_message_to_staff(
    session_id: str,
    payload: SendStaffMessageRequest,
    current_user: PatientUserDep,
    session: SessionDep,
) -> dict[str, Any] | JSONResponse:
    """A patient message to the care team, through the same emergency screen as a turn.

    A flagged message is stored with the case's flag and its event in one
    commit, and the reply carries the fixed guidance. When it cannot be
    stored -- the case is still in its interview or already closed, or the
    database fails -- the patient still gets the guidance, with HTTP 200 and
    ``message_recorded: false``, never a bare error.
    """
    _require_enabled()
    signal = screen_patient_message(payload.content)
    try:
        return await _send_to_staff(session_id, payload, current_user, session, signal)
    except HTTPException:
        raise
    except Exception:
        if signal is None:
            raise
        logger.exception("simple_agent message-to-staff: a flagged message could not be recorded | session=%s", session_id)
        await _rollback_quietly(session)
        return _staff_message_not_delivered(session_id, signal, emergency_guidance(signal, handoff_recorded=False))


async def _send_to_staff(
    session_id: str,
    payload: SendStaffMessageRequest,
    current_user: User,
    session: SessionDep,
    signal: EmergencySignal | None,
) -> dict[str, Any] | JSONResponse:
    chat_session = await _get_owned_chat_session(session_id, current_user.id, session)
    existing = await _find_by_client_message_id(session_id, payload.client_message_id, session)
    if existing is not None:
        # A retry: same answer as the first time, the screen being deterministic.
        replay_signal = screen_patient_message(existing.content)
        message = emergency_guidance(replay_signal) if replay_signal else None
        return {
            **await _staff_conversation(session_id, session),
            **_staff_message_safety(replay_signal, message, recorded=True, handoff_confirmed=True),
        }
    if chat_session.status != "COMPLETED":
        if signal is not None:
            # The interview is still open: its chat is the patient's channel.
            return _staff_message_not_delivered(session_id, signal, emergency_guidance(signal, handoff_recorded=False))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chỉ có thể nhắn cho nhân viên y tế sau khi phiên đã kết thúc và đang chờ thẩm định.",
        )
    review = await _review_row(session_id, session)
    if review is not None and review.review_status == _REVIEW_HANDED_OFF:
        if signal is not None:
            closed = f"{follow_up_safety_message(signal)}\n\n{_CLOSED_CASE_NOTE}"
            return _staff_message_not_delivered(session_id, signal, closed)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã được đóng, không thể nhắn thêm.")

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
    events: list[SimpleAgentCaseEvent] = []
    if signal is not None:
        events.append(await _stage_flag(session, chat_session, signal, review, turn_index=chat_session.turn_count))
    await session.commit()
    await _announce_quietly(events, patient_id=current_user.id)
    # Chỉ báo "có thay đổi" -- nội dung thật luôn đọc lại qua REST ở trên, nên
    # mất sự kiện này chỉ làm giao diện chậm cập nhật, không sai dữ liệu.
    try:
        bus = get_event_bus()
        await bus.publish(
            simple_case_topic(session_id), EVENT_MESSAGE_CREATED, {"session_id": session_id, "sender": "PATIENT"}
        )
        await bus.publish(
            SIMPLE_STAFF_QUEUE_TOPIC, EVENT_MESSAGE_CREATED, {"session_id": session_id, "sender": "PATIENT"}
        )
    except Exception:
        logger.exception("simple_agent message-to-staff: the new message could not be announced")
    return {
        **await _staff_conversation(session_id, session),
        **_staff_message_safety(
            signal, emergency_guidance(signal) if signal else None, recorded=True, handoff_confirmed=True
        ),
    }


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
    # The nurse closes the case. An alert stops the AI interview before
    # COMPLETED, but its signed handoff opens the same window as GET reports.
    if not review_info or review_info["review_status"] != _REVIEW_HANDED_OFF:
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

