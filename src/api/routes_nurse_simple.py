"""Nurse/HITL review routes for ``simple_agent`` cases.

Reads/writes ``SimpleAgentNurseReview`` (one row per reviewable case, created
by the patient routes when the case becomes reviewable), the case events log
``SimpleAgentCaseEvent``, and reads the patient-side ``simple_agent_*``
tables. It never touches the DeepAgent ``TriageCase``/``NurseReviewState``.

Concurrency contract (roadmap P0/P1, 05/12/2026):

- every state transition is ONE conditional statement --
  ``UPDATE ... SET ..., version = version + 1 WHERE session_id = :id AND
  version = :expected`` -- so of two nurses acting on the same version,
  exactly one succeeds and the other gets 409 with the current version, even
  across processes;
- the transition and its ``SimpleAgentCaseEvent`` commit together, and only
  then is the change announced over WebSocket (with the durable ``event_id``);
- every GET is read-only: the queue filters, sorts and paginates in SQL, and a
  legacy case without a review row reads as the table's defaults.

Auth reuses ``NurseUserDep`` unchanged (``src/api/dependencies.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, exists, func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from src.agents.simple_agent_runtime import get_simple_agent_runtime
from src.api.dependencies import NurseUserDep, SessionDep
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
from src.services.simple_alert_lifecycle import acknowledged_at, case_alert, is_overdue, unseen_alert_clauses
from src.services.simple_decision_record import (
    conclude_with_staff_count,
    latest_decision_record,
    render_handoff,
    stage_decision_record,
)
from src.services.simple_nurse_dashboard import (
    DEFAULT_WINDOW_DAYS,
    REVIEWABLE_CLAUSE,
    WINDOW_DAYS_CHOICES,
    NurseDashboardDTO,
    ai_proposed_esi,
    build_nurse_dashboard,
)
from src.simple_agent.answer_hints import concept_display_label
from src.simple_agent.case_events import (
    ALERT_ACKNOWLEDGED,
    CASE_CLAIMED,
    CASE_PARKED,
    CASE_RELEASED,
    CASE_RESTORED,
    DECISION_RECORDED,
    RESOURCE_COUNT_RECORDED,
    announce_case_events,
    event_to_dict,
    record_case_event,
)
from src.simple_agent.corpus import Corpus
from src.simple_agent.decision import awaits_staff_count
from src.simple_agent.follow_ups import FOLLOW_UP_WINDOW_DAYS, follow_up_closes_at, follow_up_to_dict
from src.simple_agent.persistence import deserialize_session
from src.simple_agent.profile_context import clinical_labels
from src.simple_agent.realtime import (
    EVENT_MESSAGE_CREATED,
    SIMPLE_STAFF_QUEUE_TOPIC,
    get_event_bus,
    simple_case_topic,
    simple_patient_topic,
)
from src.simple_agent.session import Session

router = APIRouter(prefix="/nurse-simple", tags=["Nurse Simple-Agent Review"])

_TERMINAL_REVIEW_STATUS = "HANDED_OFF"
# "Tạm gác lại" -- set aside by a nurse, hidden from the main QUEUE bucket
# but never a closed/decided case; restorable by anyone.
_PARKED_STATUS = "PARKED"
_WAITING_STATUS = "WAITING_REVIEW"
_ASSIGNED_STATUS = "ASSIGNED"
_MIN_PARK_REASON_LENGTH = 10
_MIN_ADJUST_NOTE_LENGTH = 10
# The corpus's own bound on fact_target:resource_count.
_RESOURCE_COUNT_MAX = 10
_REASON_CODES = frozenset(
    {"MATCHES_PROTOCOL", "ADDITIONAL_CLINICAL_JUDGMENT", "INSUFFICIENT_PATIENT_DATA", "OTHER"}
)
_QUEUE_PAGE_SIZE_MAX = 100
_EVENTS_PAGE_SIZE_MAX = 500
_DEFAULT_UNACKNOWLEDGED_ALERT_MINUTES = 5

_CARE_TEAM_CHANNEL = "CARE_TEAM"

_CLAIM_EVENT_BY_ACTION = {
    "CLAIM": CASE_CLAIMED,
    "RELEASE": CASE_RELEASED,
    "PARK": CASE_PARKED,
    "RESTORE": CASE_RESTORED,
}


class SimpleClaimRequest(BaseModel):
    version: int
    action: str  # "CLAIM" | "RELEASE" | "PARK" | "RESTORE"
    # Only meaningful (and required, >= _MIN_PARK_REASON_LENGTH chars) for PARK
    # -- why this case is being set aside, so a later reviewer (possibly a
    # different nurse) knows what to fix before pushing it back to the queue.
    reason: str | None = None


class SendCaseMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    client_message_id: str | None = None


class SimpleAlertAcknowledgeRequest(BaseModel):
    """The alert the nurse has on screen: the case's ``alert_id`` (plan §4.2).

    Required once the case's alert has an id; only a flag raised before alerts
    had ids is acknowledged without one.
    """

    alert_id: str | None = Field(default=None, max_length=64)


class SimpleResourceCountRequest(BaseModel):
    """How many kinds of resource the nurse expects the case to need (ESI decision point D)."""

    version: int
    resource_count: int = Field(ge=0, le=_RESOURCE_COUNT_MAX)


class SimpleDecisionRequest(BaseModel):
    version: int
    decision_type: str  # "CONFIRM_ESI" | "ADJUST_ESI"
    final_esi: int
    reason_code: str
    note: str | None = None


def _require_enabled() -> None:
    if not get_settings().simple_agent_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="simple_agent pilot is disabled (set SIMPLE_AGENT_ENABLED=true to enable it locally).",
        )


def _ai_proposed_esi(chat: SimpleAgentChatSession) -> int | None:
    # Defined in src/services/simple_nurse_dashboard.py so the queue and the
    # dashboard can never drift apart.
    return ai_proposed_esi(chat)


def _unacknowledged_alert_minutes() -> int:
    return getattr(get_settings(), "simple_agent_unacknowledged_alert_minutes", _DEFAULT_UNACKNOWLEDGED_ALERT_MINUTES)


def _record_to_session_dict(record: SimpleAgentSessionRecord) -> dict[str, Any]:
    """Local copy of routes_simple_triage.py's helper (kept router-independent)."""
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
        "atom_relevance_score": record.atom_relevance_score or {},
        "retrieval_query": record.retrieval_query,
        "card_gender": record.card_gender,
        "card_relationship": record.card_relationship,
        "last_question": record.last_question,
        "stale_question_streak": record.stale_question_streak,
        "confirmation_offered": record.confirmation_offered,
        "resource_count_estimated": record.resource_count_estimated,
        "resource_count_hypothesis": record.resource_count_hypothesis,
        "resource_count_hypothesis_used": bool(record.resource_count_hypothesis_used),
        "staff_resource_count": record.staff_resource_count,
        "history": record.history,
        "tool_log_tail": record.tool_log_tail,
    }


async def _patient_contact_block(session: AsyncSession, chat: SimpleAgentChatSession) -> dict[str, Any]:
    """Danh tính và đường liên lạc của người bệnh trong một ca đã hoàn tất.

    Thuần đọc, và chỉ phục vụ endpoint đã đứng sau ``NurseUserDep`` -- cùng
    mô hình phân quyền mà hàng đợi production đang dùng (xem
    ``NurseQueueItemDTO.patient_name``: "Họ tên đầy đủ, chỉ trả qua API dành
    cho nhân viên lâm sàng"). Không có đường nào khác để lấy dữ liệu này:
    ``/profiles/{id}`` đứng sau ``PatientUserDep`` và còn lọc theo
    ``user_id == current_user.id``, nên điều dưỡng gọi vào sẽ 404.

    ``profile`` là thẻ hồ sơ EHR đã chọn lúc ``/start``. Nó có thể là hồ sơ
    người thân chứ không phải chủ tài khoản -- đúng tình huống "gọi cho ai"
    mà điều dưỡng cần phân biệt, nên hai khối tài khoản và thẻ hồ sơ được
    trả riêng thay vì trộn làm một.
    """
    user = (
        await session.execute(select(User).where(User.id == chat.patient_id))
    ).scalars().first()

    profile: EHRProfile | None = None
    if chat.profile_id:
        profile = (
            await session.execute(select(EHRProfile).where(
                EHRProfile.id == chat.profile_id, EHRProfile.user_id == chat.patient_id,
            ))
        ).scalars().first()

    return {
        "account": {
            "full_name": user.full_name if user else None,
            "email": user.email if user else None,
            "phone": user.phone if user else None,
        },
        # None = phiên ẩn danh: bệnh nhân không gắn thẻ hồ sơ nào lúc bắt đầu.
        "profile": None
        if profile is None
        else {
            "full_name": profile.full_name,
            "relationship_type": profile.relationship_type,
            "is_primary": profile.is_primary,
            "age": profile.age,
            "gender": profile.gender,
            "phone_number": profile.phone_number,
            "blood_type": profile.blood_type,
            "chronic_conditions": clinical_labels(profile.chronic_conditions),
            "allergies": clinical_labels(profile.allergies, details=("severity",)),
            "daily_medications": clinical_labels(profile.daily_medications, details=("dosage", "frequency")),
            "emergency_contact_name": profile.emergency_contact_name,
            "emergency_contact_phone": profile.emergency_contact_phone,
        },
    }


async def _get_chat_session_or_404(session: AsyncSession, session_id: str) -> SimpleAgentChatSession:
    chat = (
        await session.execute(
            select(SimpleAgentChatSession).where(SimpleAgentChatSession.session_id == session_id)
        )
    ).scalars().first()
    if chat is None or not _is_reviewable(chat):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy ca simple_agent đã hoàn tất để thẩm định.",
        )
    return chat


def _is_reviewable(chat: SimpleAgentChatSession) -> bool:
    # A case flagged by the pre-LLM emergency screen is reviewable while the
    # patient is still talking: it exists so a human can look *now*.
    return chat.status == "COMPLETED" or (chat.status == "ACTIVE" and bool(chat.attention_required))


# SQL twin of `_is_reviewable`. Defined once in the dashboard service so the
# queue and the dashboard can never count two different sets of cases.
_REVIEWABLE_CLAUSE = REVIEWABLE_CLAUSE


async def _load_record(session: AsyncSession, session_id: str) -> SimpleAgentSessionRecord | None:
    return (
        await session.execute(
            select(SimpleAgentSessionRecord).where(SimpleAgentSessionRecord.session_id == session_id)
        )
    ).scalars().first()


def _takes_resource_count(
    chat: SimpleAgentChatSession, review: SimpleAgentNurseReview, engine: Session, corpus: Corpus
) -> bool:
    """Whether a resource count from the nurse would let the criteria decide this case.

    Never on a flagged case: a danger sign is assessed by a person at once,
    not sorted by how many resources it may need (ESI asks A and B before D).
    """
    return (
        chat.status == "COMPLETED"
        and not chat.attention_required
        and review.review_status != _TERMINAL_REVIEW_STATUS
        and awaits_staff_count(corpus, engine)
    )


async def _load_review(session: AsyncSession, session_id: str) -> SimpleAgentNurseReview | None:
    return (
        await session.execute(
            select(SimpleAgentNurseReview).where(SimpleAgentNurseReview.session_id == session_id)
        )
    ).scalars().first()


def _review_or_default(review: SimpleAgentNurseReview | None, session_id: str) -> SimpleAgentNurseReview:
    """A legacy case without a review row reads as the table's defaults (never persisted)."""
    return review if review is not None else SimpleAgentNurseReview(session_id=session_id)


async def _get_or_create_review(session: AsyncSession, session_id: str) -> SimpleAgentNurseReview:
    """For write endpoints only. Rows are normally created with the case; this
    covers a legacy case created before that, race-safe across processes."""
    review = await _load_review(session, session_id)
    if review is not None:
        return review
    session.add(SimpleAgentNurseReview(session_id=session_id))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()  # another request created it first
    review = await _load_review(session, session_id)
    if review is None:  # pragma: no cover - only if the case vanished meanwhile
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy ca để thẩm định.")
    return review


def _version_conflict(current_version: int | None) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "CASE_VERSION_CONFLICT",
            "message": "Ca đã được cập nhật bởi người khác. Vui lòng tải lại dữ liệu.",
            "current_version": current_version,
        },
    )


def _assert_version(review: SimpleAgentNurseReview, expected: int) -> None:
    """Fast, friendly pre-check. The atomic guarantee is ``_transition_review``."""
    if review.version != expected:
        raise _version_conflict(review.version)


def _assert_assignee(review: SimpleAgentNurseReview, nurse: User) -> None:
    if review.assigned_nurse_id != nurse.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bạn phải nhận ca này trước khi ra quyết định.",
        )


async def _transition_review(
    session: AsyncSession, review: SimpleAgentNurseReview, expected_version: int, values: dict[str, Any]
) -> None:
    """Apply ``values`` only if the row is still at ``expected_version``.

    One conditional UPDATE: the database, not this process, decides which of
    two concurrent nurses wins. The loser's transaction is rolled back and it
    gets 409 with the version that won. Does not commit on success, so the
    caller can stage the matching case event in the same transaction.
    """
    # Read before the UPDATE: a rollback expires every loaded object.
    session_id = review.session_id
    result = await session.execute(
        update(SimpleAgentNurseReview)
        .where(
            SimpleAgentNurseReview.session_id == session_id,
            SimpleAgentNurseReview.version == expected_version,
        )
        .values(**values, version=SimpleAgentNurseReview.version + 1, updated_at=get_utc_now())
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await session.rollback()
        current_version = (
            await session.execute(
                select(SimpleAgentNurseReview.version).where(SimpleAgentNurseReview.session_id == session_id)
            )
        ).scalar_one_or_none()
        raise _version_conflict(current_version)


async def _unread_from_patient_by_session(session: AsyncSession, session_ids: list[str]) -> dict[str, int]:
    """Care-team messages from the patient the clinical side hasn't read yet, batched."""
    if not session_ids:
        return {}
    rows = (
        await session.execute(
            select(SimpleAgentChatMessage.session_id, func.count())
            .where(
                SimpleAgentChatMessage.session_id.in_(session_ids),
                SimpleAgentChatMessage.channel == _CARE_TEAM_CHANNEL,
                SimpleAgentChatMessage.sender == "PATIENT",
                SimpleAgentChatMessage.read_at.is_(None),
            )
            .group_by(SimpleAgentChatMessage.session_id)
        )
    ).all()
    return dict(rows)


def _alert_overdue(chat: SimpleAgentChatSession, review: SimpleAgentNurseReview) -> bool:
    """Flagged, nobody has seen the current alert, and the window has passed (plan §4.2)."""
    return is_overdue(chat, review, now=get_utc_now(), minutes=_unacknowledged_alert_minutes())


def _alert_fields(chat: SimpleAgentChatSession, review: SimpleAgentNurseReview) -> dict[str, Any]:
    """The alert block of the queue item and the case detail.

    ``alert_id`` is what an acknowledgement must name. The acknowledgement
    shown is the one of the CURRENT alert: one given for an earlier alert
    reads as none, so a new signal never looks already seen.
    """
    acknowledged = acknowledged_at(chat, review)
    return {
        "alert_id": chat.attention_alert_id,
        "alert_acknowledged_at": acknowledged.isoformat() if acknowledged else None,
        "alert_acknowledged_by": review.alert_acknowledged_by if acknowledged else None,
        "alert_overdue": _alert_overdue(chat, review),
    }


def _queue_item(
    chat: SimpleAgentChatSession,
    review: SimpleAgentNurseReview,
    unread_count: int,
    patient_email: str | None,
    patient_name: str | None,
) -> dict[str, Any]:
    ai_esi = _ai_proposed_esi(chat)
    waiting_since = chat.completed_at or chat.attention_raised_at or chat.started_at
    decided_at = review.decided_at or review.handed_off_at
    return {
        "session_id": chat.session_id,
        "initial_message": chat.initial_message,
        "final_action": chat.final_action,
        "ai_proposed_esi": ai_esi,
        "is_insufficient": chat.final_action == "RETURN_INCOMPLETE",
        # "Cần xem ngay" from the emergency screen -- a reason, not an ESI.
        "session_status": chat.status,
        "attention_required": bool(chat.attention_required),
        "attention_reason": chat.attention_reason,
        "attention_raised_at": chat.attention_raised_at.isoformat() if chat.attention_raised_at else None,
        **_alert_fields(chat, review),
        "turn_count": chat.turn_count,
        "waiting_since": waiting_since.isoformat(),
        "review_status": review.review_status,
        "assigned_nurse_id": review.assigned_nurse_id,
        "case_version": review.version,
        "unread_count": unread_count,
        "patient_email": patient_email,
        "patient_name": patient_name,
        # DECIDED-tab display.
        "final_esi": review.final_esi,
        "decision_type": review.decision_type,
        "decision_note": review.decision_note,
        "decided_at": decided_at.isoformat() if decided_at else None,
        # PARKED-tab display.
        "parked_at": review.parked_at.isoformat() if review.parked_at else None,
        "parked_by_nurse_id": review.parked_by_nurse_id,
        "parked_reason": review.parked_reason,
        "corpus_release_id": chat.corpus_release_id,
    }


def _urgency_rank(item: dict[str, Any]) -> int:
    rank = item["ai_proposed_esi"] if item["ai_proposed_esi"] is not None else 6
    return min(rank, 1) if item["attention_required"] else rank


# SQL twins of the item fields above, so the queue sorts and pages in the DB.
_REVIEW_STATUS_SQL = func.coalesce(SimpleAgentNurseReview.review_status, _WAITING_STATUS)
# A flagged case without an ESI yet ranks with ESI 1: unknown acuity with a
# danger sign is not "least urgent".
_URGENCY_SQL = case(
    (SimpleAgentChatSession.attention_required.is_(True), 1),
    else_=func.coalesce(SimpleAgentChatSession.ai_proposed_esi, 6),
)
_WAITING_SINCE_SQL = func.coalesce(
    SimpleAgentChatSession.completed_at, SimpleAgentChatSession.attention_raised_at, SimpleAgentChatSession.started_at
)
_DECIDED_AT_SQL = func.coalesce(SimpleAgentNurseReview.decided_at, SimpleAgentNurseReview.handed_off_at)


def _parse_esi_levels(raw: str | None) -> set[int]:
    if not raw:
        return set()
    try:
        return {int(token) for token in raw.split(",") if token.strip()}
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="esi_levels phải là danh sách số nguyên phân cách bằng dấu phẩy.",
        ) from None


@router.get("/queue", status_code=status.HTTP_200_OK)
async def get_simple_nurse_queue(
    nurse: NurseUserDep,
    session: SessionDep,
    bucket: Literal["QUEUE", "PARKED", "DECIDED"] = Query(
        "QUEUE", description="QUEUE = đang chờ; PARKED = tạm gác lại; DECIDED = đã xác nhận/điều chỉnh"
    ),
    mine_only: bool = Query(False, description="Chỉ lấy ca do điều dưỡng hiện tại phụ trách"),
    q: str | None = Query(None, description="Lọc theo mã ca hoặc mô tả triệu chứng"),
    patient_email: str | None = Query(None, description="Lọc theo email bệnh nhân"),
    esi_levels: str | None = Query(
        None, description="Lọc theo mức ESI AI đề xuất, phân cách bằng dấu phẩy (vd '2,3')."
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=_QUEUE_PAGE_SIZE_MAX),
) -> dict[str, Any]:
    """Prioritized, filterable, paginated view over reviewable cases.

    Three buckets share this endpoint (QUEUE / PARKED / DECIDED). Filtering,
    ordering, counting and pagination all run in SQL, and the endpoint never
    writes. Ordering: QUEUE/PARKED by urgency (a flagged case ranks with ESI 1,
    no proposal last) then wait time; DECIDED by most recent decision.

    ``summary`` reflects the bucket+search+email+ESI-filtered set *before*
    ``mine_only`` and pagination, so ``mine_count`` stays meaningful on every
    tab. In the shared QUEUE view a case claimed by someone only appears to
    its assignee (via ``mine_only``).
    """
    _require_enabled()
    conditions: list[Any] = [_REVIEWABLE_CLAUSE]
    if bucket == "QUEUE":
        conditions.append(_REVIEW_STATUS_SQL.not_in([_TERMINAL_REVIEW_STATUS, _PARKED_STATUS]))
    elif bucket == "PARKED":
        conditions.append(_REVIEW_STATUS_SQL == _PARKED_STATUS)
    else:
        conditions.append(_REVIEW_STATUS_SQL == _TERMINAL_REVIEW_STATUS)
    if q and q.strip():
        needle = q.strip().lower()
        conditions.append(
            or_(
                func.lower(SimpleAgentChatSession.session_id).contains(needle, autoescape=True),
                func.lower(SimpleAgentChatSession.initial_message).contains(needle, autoescape=True),
            )
        )
    if patient_email and patient_email.strip():
        conditions.append(func.lower(User.email).contains(patient_email.strip().lower(), autoescape=True))
    allowed_levels = _parse_esi_levels(esi_levels)
    if allowed_levels:
        # A flagged case counts at its urgency rank too, so an "ESI 1-2" view
        # cannot hide a danger sign that has no ESI yet.
        conditions.append(
            or_(SimpleAgentChatSession.ai_proposed_esi.in_(allowed_levels), _URGENCY_SQL.in_(allowed_levels))
        )

    def _scoped(statement: Any) -> Any:
        return (
            statement.select_from(SimpleAgentChatSession)
            .join(User, User.id == SimpleAgentChatSession.patient_id)
            .outerjoin(SimpleAgentNurseReview, SimpleAgentNurseReview.session_id == SimpleAgentChatSession.session_id)
            .where(*conditions)
        )

    total_waiting, mine_count, insufficient_count = (
        await session.execute(
            _scoped(
                select(
                    func.count(),
                    func.coalesce(func.sum(case((SimpleAgentNurseReview.assigned_nurse_id == nurse.id, 1), else_=0)), 0),
                    func.coalesce(
                        func.sum(case((SimpleAgentChatSession.final_action == "RETURN_INCOMPLETE", 1), else_=0)), 0
                    ),
                )
            )
        )
    ).one()

    list_conditions: list[Any] = []
    if mine_only:
        list_conditions.append(SimpleAgentNurseReview.assigned_nurse_id == nurse.id)
    elif bucket == "QUEUE":
        list_conditions.append(SimpleAgentNurseReview.assigned_nurse_id.is_(None))

    total_items = (
        await session.execute(_scoped(select(func.count())).where(*list_conditions))
    ).scalar_one()
    total_pages = max(1, -(-total_items // page_size))
    current_page = min(page, total_pages)

    ordering = (
        (_DECIDED_AT_SQL.desc(), SimpleAgentChatSession.session_id)
        if bucket == "DECIDED"
        else (_URGENCY_SQL.asc(), _WAITING_SINCE_SQL.asc(), SimpleAgentChatSession.session_id)
    )
    rows = (
        await session.execute(
            _scoped(select(SimpleAgentChatSession, SimpleAgentNurseReview, User.email, User.full_name))
            .where(*list_conditions)
            .order_by(*ordering)
            .offset((current_page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    unread = await _unread_from_patient_by_session(session, [chat.session_id for chat, *_ in rows])
    alert_overdue_count = (
        await session.execute(
            _scoped(select(func.count())).where(
                *unseen_alert_clauses(),
                SimpleAgentChatSession.attention_raised_at
                <= get_utc_now() - timedelta(minutes=_unacknowledged_alert_minutes()),
            )
        )
    ).scalar_one()

    return {
        "items": [
            _queue_item(chat, _review_or_default(review, chat.session_id), unread.get(chat.session_id, 0), email, name)
            for chat, review, email, name in rows
        ],
        "summary": {
            "total_waiting": int(total_waiting),
            "mine_count": int(mine_count),
            "insufficient_count": int(insufficient_count),
            "alert_overdue_count": int(alert_overdue_count),
        },
        "pagination": {
            "page": current_page,
            "page_size": page_size,
            "total_items": int(total_items),
            "total_pages": total_pages,
        },
    }


def _dashboard_concept_label() -> Callable[[str], str | None] | None:
    """Tên hiển thị của concept triệu chứng cho khối quy mô người bệnh.

    Corpus chỉ có khi runtime simple_agent đã dựng; chưa có thì bảng số liệu vẫn
    trả đủ, triệu chứng giữ nguyên mã concept thay vì làm hỏng cả trang.
    """
    try:
        corpus = get_simple_agent_runtime().corpus
    except RuntimeError:
        return None
    return lambda concept_id: concept_display_label(corpus, concept_id)


@router.get("/dashboard", response_model=NurseDashboardDTO, status_code=status.HTTP_200_OK)
async def get_simple_nurse_dashboard(
    nurse: NurseUserDep,
    session: SessionDep,
    days: int = Query(
        DEFAULT_WINDOW_DAYS,
        description="Bề rộng phần lịch sử, tính bằng ngày: 7, 14, 30 hoặc 90. Ảnh chụp hàng đợi không phụ thuộc giá trị này.",
    ),
) -> NurseDashboardDTO:
    """Số liệu tổng quan của trạm điều phối, đọc từ đúng tập ca mà hàng đợi dùng.

    Chỉ đọc, không tạo dòng review lười như `GET /queue` -- xem ghi chú đầu
    `src/services/simple_nurse_dashboard.py`. `nurse.id` chỉ dùng để tách ra
    phần "ca của tôi"; mọi con số còn lại là của cả kíp trực.
    """
    _require_enabled()
    if days not in WINDOW_DAYS_CHOICES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"days phải là một trong {', '.join(str(choice) for choice in WINDOW_DAYS_CHOICES)}.",
        )
    return await build_nurse_dashboard(session, nurse.id, window_days=days, concept_label=_dashboard_concept_label())


def _follow_up_closes_iso(review: SimpleAgentNurseReview) -> str | None:
    """End of the patient's check-in window, counted from the nurse's decision."""
    closes_at = follow_up_closes_at(review.decided_at or review.handed_off_at)
    return f"{closes_at.isoformat()}Z" if closes_at else None


@router.get("/cases/{session_id}", status_code=status.HTTP_200_OK)
async def get_simple_nurse_case(session_id: str, nurse: NurseUserDep, session: SessionDep) -> dict[str, Any]:
    """Full case detail: transcript, synthesized SBAR, review state. Read-only."""
    _require_enabled()
    chat = await _get_chat_session_or_404(session, session_id)
    review = _review_or_default(await _load_review(session, session_id), session_id)

    record = await _load_record(session, session_id)
    messages = (
        await session.execute(
            select(SimpleAgentChatMessage)
            .where(
                SimpleAgentChatMessage.session_id == session_id,
                # Care-team messages are a separate conversation (GET .../care-team).
                or_(SimpleAgentChatMessage.channel == "TRIAGE", SimpleAgentChatMessage.channel.is_(None)),
            )
            .order_by(SimpleAgentChatMessage.turn_index, SimpleAgentChatMessage.created_at)
        )
    ).scalars().all()

    # Check-ins the patient sent after the case was closed, newest first.
    follow_ups = (
        await session.execute(
            select(SimpleAgentFollowUp)
            .where(SimpleAgentFollowUp.session_id == session_id)
            .order_by(SimpleAgentFollowUp.created_at.desc())
        )
    ).scalars().all()

    # Read from the case's decision record, never rebuilt from the loaded
    # corpus once the case concluded (plan P0-07).
    sbar: dict[str, Any] | None = None
    resource_count: dict[str, Any] = {"needed": False, "value": None}
    if record is not None:
        engine = deserialize_session(_record_to_session_dict(record))
        corpus = get_simple_agent_runtime().corpus
        sbar = render_handoff(
            chat=chat,
            record=await latest_decision_record(session, session_id),
            engine_session=engine,
            corpus=corpus,
            alert=case_alert(chat, review),
        )
        resource_count = {
            "needed": _takes_resource_count(chat, review, engine, corpus),
            "value": engine.staff_resource_count,
        }

    return {
        "session_id": session_id,
        "patient": await _patient_contact_block(session, chat),
        "initial_message": chat.initial_message,
        "final_action": chat.final_action,
        "final_message": chat.final_message,
        "ai_proposed_esi": _ai_proposed_esi(chat),
        "matched_esi_levels": chat.matched_esi_levels,
        "final_concepts": chat.final_concepts,
        "session_status": chat.status,
        "attention_required": bool(chat.attention_required),
        "attention_reason": chat.attention_reason,
        "attention_raised_at": chat.attention_raised_at.isoformat() if chat.attention_raised_at else None,
        **_alert_fields(chat, review),
        "review_status": review.review_status,
        "assigned_nurse_id": review.assigned_nurse_id,
        "case_version": review.version,
        "final_esi": review.final_esi,
        "decision_type": review.decision_type,
        "decision_reason_code": review.decision_reason_code,
        "decision_note": review.decision_note,
        "corpus_release_id": chat.corpus_release_id,
        "corpus_checksum": chat.corpus_checksum,
        # The count only staff may give, and whether this case waits on it.
        "resource_count": resource_count,
        "sbar": sbar,
        "follow_ups": [follow_up_to_dict(row) for row in follow_ups],
        # The patient's check-in window, so the nurse sees the same 14 days.
        "follow_up_closes_at": _follow_up_closes_iso(review),
        "follow_up_window_days": FOLLOW_UP_WINDOW_DAYS,
        "messages": [
            {
                "turn_index": m.turn_index,
                "sender": m.sender,
                "content": m.content,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }


def _claim_values(payload: SimpleClaimRequest, review: SimpleAgentNurseReview, nurse: User) -> dict[str, Any]:
    """Validate a claim-family action against the loaded state; return the new values."""
    now = get_utc_now()
    if payload.action == "CLAIM":
        if review.review_status == _TERMINAL_REVIEW_STATUS:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã được đóng.")
        if review.assigned_nurse_id and review.assigned_nurse_id != nurse.id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca này đã có người khác nhận.")
        return {"assigned_nurse_id": nurse.id, "claimed_at": now, "review_status": _ASSIGNED_STATUS}
    if payload.action == "RELEASE":
        _assert_assignee(review, nurse)
        if review.review_status == _TERMINAL_REVIEW_STATUS:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã được đóng.")
        return {"assigned_nurse_id": None, "claimed_at": None, "review_status": _WAITING_STATUS}
    if payload.action == "PARK":
        if review.review_status == _TERMINAL_REVIEW_STATUS:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã đóng, không thể tạm gác lại.")
        if review.assigned_nurse_id and review.assigned_nurse_id != nurse.id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca này đang được y tá khác phụ trách.")
        if not payload.reason or len(payload.reason.strip()) < _MIN_PARK_REASON_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Tạm gác lại cần ghi lý do ít nhất {_MIN_PARK_REASON_LENGTH} ký tự.",
            )
        values: dict[str, Any] = {
            "review_status": _PARKED_STATUS,
            "parked_at": now,
            "parked_by_nurse_id": nurse.id,
            "parked_reason": payload.reason.strip(),
        }
        # Auto-claim if nobody has it yet: setting a case aside needs no
        # separate claim step first.
        if review.assigned_nurse_id is None:
            values.update(assigned_nurse_id=nurse.id, claimed_at=now)
        return values
    if payload.action == "RESTORE":
        if review.review_status != _PARKED_STATUS:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca này hiện không ở trạng thái tạm gác lại.")
        # Any nurse may restore -- the point is to make it visible again.
        return {
            "assigned_nurse_id": None,
            "claimed_at": None,
            "parked_at": None,
            "parked_by_nurse_id": None,
            "parked_reason": None,
            "review_status": _WAITING_STATUS,
        }
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="action phải là CLAIM, RELEASE, PARK hoặc RESTORE."
    )


@router.post("/cases/{session_id}/claim", status_code=status.HTTP_200_OK)
async def claim_simple_case(
    session_id: str,
    payload: SimpleClaimRequest,
    nurse: NurseUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    chat = await _get_chat_session_or_404(session, session_id)
    review = await _get_or_create_review(session, session_id)
    _assert_version(review, payload.version)
    values = _claim_values(payload, review, nurse)

    await _transition_review(session, review, payload.version, values)
    event_payload: dict[str, Any] = {"review_status": values.get("review_status")}
    if payload.action == "PARK":
        event_payload["reason"] = values["parked_reason"]
    event = record_case_event(
        session,
        session_id=session_id,
        event_type=_CLAIM_EVENT_BY_ACTION[payload.action],
        actor_type="NURSE",
        actor_id=nurse.id,
        payload=event_payload,
    )
    await session.commit()
    await session.refresh(review)
    await announce_case_events([event], patient_id=chat.patient_id)
    return {"session_id": session_id, "review_status": review.review_status, "case_version": review.version}


@router.post("/cases/{session_id}/resource-count", status_code=status.HTTP_200_OK)
async def enter_simple_resource_count(
    session_id: str,
    payload: SimpleResourceCountRequest,
    nurse: NurseUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """The nurse gives the resource count, and the case's criteria decide again with it.

    ESI 3-5 is settled by how many kinds of resource a case will need, a
    judgment the patient cannot give and the AI may not. The level this
    returns is a proposal like the AI's own: verified, recorded with its
    grounds, and waiting for the nurse's decision, which is a separate step.
    """
    _require_enabled()
    chat = await _get_chat_session_or_404(session, session_id)
    review = await _get_or_create_review(session, session_id)
    _assert_assignee(review, nurse)
    _assert_version(review, payload.version)
    record = await _load_record(session, session_id)
    corpus = get_simple_agent_runtime().corpus
    engine = deserialize_session(_record_to_session_dict(record)) if record is not None else None
    if record is None or engine is None or not _takes_resource_count(chat, review, engine, corpus):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ca này không chờ số nguồn lực. Hãy chốt mức ESI trực tiếp.",
        )

    previous_esi, previous_count = _ai_proposed_esi(chat), engine.staff_resource_count
    conclusion = conclude_with_staff_count(
        engine_session=engine, corpus=corpus, session_id=session_id, resource_count=payload.resource_count
    )
    level = conclusion.proof.proposed_esi

    # Everything below is one transaction: the version check, the count, the
    # new proposal, its record and the event stand or fall together.
    await _transition_review(session, review, payload.version, {})
    record.staff_resource_count = engine.staff_resource_count
    record.seen_atom_ids = engine.seen_atom_ids
    record.updated_at = get_utc_now()
    chat.matched_esi_levels = [level] if level is not None else []
    chat.ai_proposed_esi = level
    chat.final_action = "RETURN_MATCH" if level is not None else "RETURN_INCOMPLETE"
    chat.corpus_release_id = conclusion.proof.release_id
    chat.corpus_checksum = conclusion.proof.corpus_checksum
    stored = await stage_decision_record(session, session_id, conclusion)
    event = record_case_event(
        session,
        session_id=session_id,
        event_type=RESOURCE_COUNT_RECORDED,
        actor_type="NURSE",
        actor_id=nurse.id,
        payload={
            "resource_count": payload.resource_count,
            "previous_resource_count": previous_count,
            "ai_proposed_esi": level,
            "previous_esi": previous_esi,
            "decision_record_version": stored.version,
            "verification": conclusion.verification_status,
            "corpus_release_id": conclusion.proof.release_id,
        },
    )
    await session.commit()
    await session.refresh(review)
    await announce_case_events([event], patient_id=chat.patient_id)
    return {
        "session_id": session_id,
        "review_status": review.review_status,
        "case_version": review.version,
        "ai_proposed_esi": level,
        "resource_count": payload.resource_count,
    }


@router.post("/cases/{session_id}/decision", status_code=status.HTTP_200_OK)
async def submit_simple_decision(
    session_id: str,
    payload: SimpleDecisionRequest,
    nurse: NurseUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Confirm or adjust the AI's ESI, and close the case in the same step."""
    _require_enabled()
    chat = await _get_chat_session_or_404(session, session_id)
    review = await _get_or_create_review(session, session_id)
    _assert_assignee(review, nurse)
    _assert_version(review, payload.version)

    if review.review_status == _TERMINAL_REVIEW_STATUS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã được đóng.")
    if payload.decision_type not in {"CONFIRM_ESI", "ADJUST_ESI"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="decision_type phải là CONFIRM_ESI hoặc ADJUST_ESI.")
    if payload.reason_code not in _REASON_CODES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="reason_code không hợp lệ.")
    if not (1 <= payload.final_esi <= 5):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="final_esi phải trong khoảng 1-5.")

    ai_esi = _ai_proposed_esi(chat)
    if payload.decision_type == "CONFIRM_ESI":
        if ai_esi is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Không có mức ESI do AI đề xuất để xác nhận -- dùng ADJUST_ESI.",
            )
        if payload.final_esi != ai_esi:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Xác nhận ESI phải giữ nguyên mức AI đề xuất.")
    else:  # ADJUST_ESI
        if ai_esi is not None and payload.final_esi == ai_esi:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Mức điều chỉnh phải khác ESI do AI đề xuất.")
        if not payload.note or len(payload.note.strip()) < _MIN_ADJUST_NOTE_LENGTH:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Điều chỉnh ESI cần ghi chú lâm sàng ít nhất 10 ký tự.")

    now = get_utc_now()
    await _transition_review(
        session,
        review,
        payload.version,
        {
            "final_esi": payload.final_esi,
            "is_overridden": payload.decision_type == "ADJUST_ESI",
            "decision_type": payload.decision_type,
            "decision_reason_code": payload.reason_code,
            "decision_note": payload.note,
            "decided_at": now,
            "review_status": _TERMINAL_REVIEW_STATUS,
            "handed_off_at": now,
        },
    )
    event = record_case_event(
        session,
        session_id=session_id,
        event_type=DECISION_RECORDED,
        actor_type="NURSE",
        actor_id=nurse.id,
        payload={
            "review_status": _TERMINAL_REVIEW_STATUS,
            "decision_type": payload.decision_type,
            "final_esi": payload.final_esi,
            "ai_proposed_esi": ai_esi,
            "reason_code": payload.reason_code,
            "corpus_release_id": chat.corpus_release_id,
        },
    )
    await session.commit()
    await session.refresh(review)
    # The decision is committed first; the patient UI treats the event only
    # as a prompt to re-read the persisted decision.
    await announce_case_events([event], patient_id=chat.patient_id)
    return {
        "session_id": session_id,
        "review_status": review.review_status,
        "case_version": review.version,
        "final_esi": review.final_esi,
    }


@router.post("/cases/{session_id}/acknowledge-alert", status_code=status.HTTP_200_OK)
async def acknowledge_simple_alert(
    session_id: str,
    nurse: NurseUserDep,
    session: SessionDep,
    payload: SimpleAlertAcknowledgeRequest | None = None,
) -> dict[str, Any]:
    """"Đã nhận cảnh báo": a human saw the case's current emergency alert.

    The request names the alert on the nurse's screen (plan §4.2). If the
    patient's newer message has replaced it since, the request is refused
    with 409: an acknowledgement never covers a signal nobody displayed.
    Idempotent and version-neutral -- the first acknowledgement of an alert
    wins, later ones return it unchanged. Does not claim the case.
    """
    _require_enabled()
    chat = await _get_chat_session_or_404(session, session_id)
    if not chat.attention_required:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca này không có cảnh báo cần xác nhận.")
    named = payload.alert_id if payload is not None else None
    if named != chat.attention_alert_id:
        raise _alert_superseded(chat.attention_alert_id)
    review = await _get_or_create_review(session, session_id)
    if acknowledged_at(chat, review) is None:
        now = get_utc_now()
        result = await session.execute(
            update(SimpleAgentNurseReview)
            .where(SimpleAgentNurseReview.session_id == session_id, *_acknowledgement_still_due(chat))
            .values(alert_acknowledged_at=now, alert_acknowledged_by=nurse.id, acknowledged_alert_id=named)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            seconds = (now - chat.attention_raised_at).total_seconds() if chat.attention_raised_at else None
            event = record_case_event(
                session,
                session_id=session_id,
                event_type=ALERT_ACKNOWLEDGED,
                actor_type="NURSE",
                actor_id=nurse.id,
                payload={"alert_id": named, "seconds_since_flag": round(seconds, 1) if seconds is not None else None},
            )
            await session.commit()
            await announce_case_events([event], patient_id=chat.patient_id)
        else:
            await session.rollback()
        await session.refresh(chat)
        await session.refresh(review)
        if chat.attention_alert_id != named:
            raise _alert_superseded(chat.attention_alert_id)
    acknowledged = acknowledged_at(chat, review)
    return {
        "session_id": session_id,
        "alert_id": chat.attention_alert_id,
        "alert_acknowledged_at": acknowledged.isoformat() if acknowledged else None,
        "alert_acknowledged_by": review.alert_acknowledged_by if acknowledged else None,
        "case_version": review.version,
    }


def _alert_superseded(current_alert_id: str | None) -> HTTPException:
    """The acknowledgement named an alert the patient's newer message has replaced."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "ALERT_SUPERSEDED",
            "message": "Ca này vừa có cảnh báo mới chưa ai xác nhận. Hãy đọc lại ca rồi xác nhận cảnh báo đang hiển thị.",
            "current_alert_id": current_alert_id,
        },
    )


def _acknowledgement_still_due(chat: SimpleAgentChatSession) -> tuple[Any, ...]:
    """Guards of the acknowledgement UPDATE, so it is atomic against a new signal and a second nurse.

    The case must still carry the alert the request named (a patient message
    committed in between changes it), and no acknowledgement of that alert
    may be stored yet (the first one wins).
    """
    case_row, review = SimpleAgentChatSession, SimpleAgentNurseReview
    if chat.attention_alert_id is not None:
        still_current = case_row.attention_alert_id == chat.attention_alert_id
        not_yet = or_(review.acknowledged_alert_id.is_(None), review.acknowledged_alert_id != chat.attention_alert_id)
    else:
        # A flag from before alerts had ids: its raise time is what identifies it.
        still_current = and_(
            case_row.attention_alert_id.is_(None), case_row.attention_raised_at == chat.attention_raised_at
        )
        not_yet = or_(
            review.alert_acknowledged_at.is_(None), review.alert_acknowledged_at < chat.attention_raised_at
        )
    return (
        not_yet,
        exists().where(
            case_row.session_id == chat.session_id, case_row.attention_required.is_(True), still_current
        ),
    )


async def _events_with_actor_names(session: AsyncSession, rows: list[SimpleAgentCaseEvent]) -> list[dict[str, Any]]:
    actor_ids = {row.actor_id for row in rows if row.actor_id}
    names: dict[str, str | None] = {}
    if actor_ids:
        names = dict(
            (await session.execute(select(User.id, User.full_name).where(User.id.in_(actor_ids)))).all()
        )
    return [{**event_to_dict(row), "actor_name": names.get(row.actor_id) if row.actor_id else None} for row in rows]


@router.get("/cases/{session_id}/events", status_code=status.HTTP_200_OK)
async def get_simple_case_events(session_id: str, nurse: NurseUserDep, session: SessionDep) -> dict[str, Any]:
    """Audit trail of one case: who changed what, when, in order."""
    _require_enabled()
    await _get_chat_session_or_404(session, session_id)
    rows = list(
        (
            await session.execute(
                select(SimpleAgentCaseEvent)
                .where(SimpleAgentCaseEvent.session_id == session_id)
                .order_by(SimpleAgentCaseEvent.id)
            )
        ).scalars().all()
    )
    return {"session_id": session_id, "events": await _events_with_actor_names(session, rows)}


@router.get("/events", status_code=status.HTTP_200_OK)
async def replay_simple_case_events(
    nurse: NurseUserDep,
    session: SessionDep,
    after_id: int = Query(0, ge=0, description="Trả các sự kiện có id lớn hơn giá trị này"),
    limit: int = Query(200, ge=1, le=_EVENTS_PAGE_SIZE_MAX),
) -> dict[str, Any]:
    """Catch-up feed for a client that reconnects: every event after its cursor.

    WebSocket messages only accelerate the screen; this is the durable read.
    """
    _require_enabled()
    rows = list(
        (
            await session.execute(
                select(SimpleAgentCaseEvent)
                .where(SimpleAgentCaseEvent.id > after_id)
                .order_by(SimpleAgentCaseEvent.id)
                .limit(limit)
            )
        ).scalars().all()
    )
    events = await _events_with_actor_names(session, rows)
    return {
        "events": events,
        "last_id": events[-1]["id"] if events else after_id,
        "has_more": len(events) == limit,
    }


# -- care-team chat (nurse side) ---------------------------------------------
#
# Mirrors routes_nurse.py's send_case_message/mark_case_messages_read/
# get_case_care_team_thread, but on SimpleAgentChatMessage/SimpleAgentNurseReview.
# See routes_simple_triage.py for the patient-side counterpart.


async def _find_by_client_message_id(
    session: AsyncSession, session_id: str, client_message_id: str | None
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


async def _case_care_team_thread(session: AsyncSession, session_id: str) -> dict[str, Any]:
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
    unread_count = sum(1 for row in rows if row.sender == "PATIENT" and row.read_at is None)
    return {
        "session_id": session_id,
        "unread_count": unread_count,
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


@router.post("/cases/{session_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_case_message(
    session_id: str,
    payload: SendCaseMessageRequest,
    nurse: NurseUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Reply to the patient. Auto-claims the case if nobody has yet -- a nurse
    skimming unread messages shouldn't need a separate claim step first."""
    _require_enabled()
    chat = await _get_chat_session_or_404(session, session_id)
    review = await _get_or_create_review(session, session_id)
    if review.review_status == _TERMINAL_REVIEW_STATUS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca đã được đóng, không thể nhắn thêm.")
    if review.assigned_nurse_id is not None and review.assigned_nurse_id != nurse.id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ca này đang được y tá khác phụ trách.")

    existing = await _find_by_client_message_id(session, session_id, payload.client_message_id)
    if existing is not None:
        return await _case_care_team_thread(session, session_id)

    events: list[SimpleAgentCaseEvent] = []
    if review.assigned_nurse_id is None:
        await _transition_review(
            session,
            review,
            review.version,
            {"assigned_nurse_id": nurse.id, "claimed_at": get_utc_now(), "review_status": _ASSIGNED_STATUS},
        )
        events.append(
            record_case_event(
                session,
                session_id=session_id,
                event_type=CASE_CLAIMED,
                actor_type="NURSE",
                actor_id=nurse.id,
                payload={"review_status": _ASSIGNED_STATUS, "via": "reply"},
            )
        )
    session.add(
        SimpleAgentChatMessage(
            session_id=session_id,
            turn_index=chat.turn_count,
            sender="NURSE",
            content=payload.content,
            channel=_CARE_TEAM_CHANNEL,
            client_message_id=payload.client_message_id,
        )
    )
    await session.commit()
    await announce_case_events(events, patient_id=chat.patient_id)
    # Only "something changed" -- content is always re-read over REST.
    bus = get_event_bus()
    message_event = {"session_id": session_id, "sender": "NURSE"}
    await bus.publish(simple_case_topic(session_id), EVENT_MESSAGE_CREATED, message_event)
    await bus.publish(simple_patient_topic(chat.patient_id), EVENT_MESSAGE_CREATED, message_event)
    await bus.publish(SIMPLE_STAFF_QUEUE_TOPIC, EVENT_MESSAGE_CREATED, message_event)
    return await _case_care_team_thread(session, session_id)


@router.post("/cases/{session_id}/messages/read", status_code=status.HTTP_200_OK)
async def mark_case_messages_read(
    session_id: str,
    nurse: NurseUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    _require_enabled()
    await _get_chat_session_or_404(session, session_id)
    unread = (
        await session.execute(
            select(SimpleAgentChatMessage).where(
                SimpleAgentChatMessage.session_id == session_id,
                SimpleAgentChatMessage.channel == _CARE_TEAM_CHANNEL,
                SimpleAgentChatMessage.sender == "PATIENT",
                SimpleAgentChatMessage.read_at.is_(None),
            )
        )
    ).scalars().all()
    now = get_utc_now()
    for row in unread:
        row.read_at = now
    await session.commit()
    return await _case_care_team_thread(session, session_id)


@router.get("/cases/{session_id}/care-team", status_code=status.HTTP_200_OK)
async def get_case_care_team_thread(
    session_id: str,
    nurse: NurseUserDep,
    session: SessionDep,
) -> dict[str, Any]:
    """Readable without claiming the case -- a nurse can see what a patient
    said before deciding whether to pick the case up."""
    _require_enabled()
    await _get_chat_session_or_404(session, session_id)
    return await _case_care_team_thread(session, session_id)
