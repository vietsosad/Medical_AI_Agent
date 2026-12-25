"""Pure-Python SBAR handoff for a simple_agent case, for nurse review (plan §7).

Deterministic string assembly over already-decided state: never an LLM call,
never an input to ``decision.py``/``agent.py``. Same five keys as the
production ``SbarReportDTO`` (``situation``/``background``/``assessment``/
``recommendation``/``citations``), so the existing screens render it, plus
``kind``, ``proposed_esi`` and ``pending_verification`` (``sbar_version`` 2).

One case, one proposal or none (plan P0-06, 17/12/2026):

- ``PROPOSAL``: exactly one ESI level, the most urgent one a proven criterion
  supports. ``citations`` lists only those criteria, each with the conditions
  that proved it and whose value did (``origin``). A less urgent level proven
  alongside it never reaches the handoff; it stays in the turn's audit trail.
- ``INTAKE``: no criterion is proven. An intake note rather than a proposal:
  what was reported, no level, no citation -- a criterion that was only
  searched, is missing information or is contradicted grounds nothing -- and
  what the nurse needs to verify.
- ``UNVERIFIED_PROPOSAL``: a level is stored for the case, but no criterion
  proving it can be shown from the case's data today (a case saved under an
  older rule). The level is named as stored and unverified, nothing is cited,
  and the nurse assesses afresh.
- ``ALERT_HANDOFF`` (plan §7.2, Mẫu A): the emergency screen flagged the case
  and there is no proven proposal -- under ADR-0002 the AI interview stops at
  the flag. A structured urgent handoff, not a proposal: the alert and
  whether anyone has confirmed seeing it, no level, no citation, and one
  action for the nurse on duty.

An open alert is stated in the situation of every kind (the "open flags" of
plan §7.1); the alert's wording says what the screen detected, never an ESI.

A concluded case's handoff is built once, when the case concludes, from the
release it concluded against, and stored with its proof
(``src/services/simple_decision_record.py``, plan P0-07). ``with_alert`` adds
the live alert to that stored handoff exactly as ``build_simple_agent_sbar``
adds it to a fresh one. A case concluded before records existed has nothing to
read back: ``legacy_sbar`` names its stored level as unverified and cites
nothing, rather than rebuilding grounds from today's corpus (plan T16).

The assessment never copies the chat's closing message, and the
recommendation says who does what without promising a time. Every clinical
statement comes from the reported facts or a proven criterion; nothing here
names a diagnosis.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .answer_hints import concept_display_label
from .corpus import Corpus
from .criterion_scope import fits, written_for
from .decision import (
    MODEL_ESTIMATE,
    RESOURCE_COUNT_FACT_ID,
    STAFF_ENTRY,
    awaiting_clinician_count,
    criteria_about,
    decision_facts,
    fact_origins,
    is_clinician_only,
    reported_facts,
)
from .proof import ProvenCriterion, proven_evidence
from .session import Session

__all__ = [
    "ALERT_HANDOFF",
    "INTAKE",
    "PROPOSAL",
    "SBAR_VERSION",
    "UNVERIFIED_PROPOSAL",
    "CaseAlert",
    "build_simple_agent_sbar",
    "conclusion_sbar",
    "legacy_sbar",
    "vietnam_clock",
    "with_alert",
]

SBAR_VERSION = 2
PROPOSAL = "PROPOSAL"
INTAKE = "INTAKE"
UNVERIFIED_PROPOSAL = "UNVERIFIED_PROPOSAL"
ALERT_HANDOFF = "ALERT_HANDOFF"

# Stored moments are naive UTC (get_utc_now); a handoff is read in Vietnam.
_VIETNAM_UTC_OFFSET = timedelta(hours=7)


@dataclass(frozen=True)
class CaseAlert:
    """The case's current emergency alert, as a handoff states it.

    ``label`` is what the screen detected (``attention_reason``); ``seen_at``
    is when a human first saw THIS alert (see
    ``src/services/simple_alert_lifecycle.py``), ``None`` while nobody has.
    """

    label: str
    raised_at: datetime
    seen_at: datetime | None = None
    # Raised by the second reading (ADR-0004), not by a rule: staff should know which.
    read_by_model: bool = False

_OPERATOR_SYMBOLS = {"EQ": "=", "NEQ": "≠", "GT": ">", "GTE": "≥", "LT": "<", "LTE": "≤"}
# The answers whose Vietnamese wording is unambiguous (see answer_hints); any
# other code is shown as recorded rather than given an unreviewed translation.
_PLAIN_ANSWERS = {"YES": "có", "NO": "không", "UNKNOWN": "không rõ", "PRESENT": "có", "ABSENT": "không"}
# Said next to a value the patient did not give.
_ORIGIN_NOTE = {MODEL_ESTIMATE: "AI ước lượng", STAFF_ENTRY: "nhân viên y tế nhập"}
_SELF_LABEL_SUFFIX = "của bạn"


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "có" if value else "không"
    if isinstance(value, str):
        return _PLAIN_ANSWERS.get(value.upper(), value)
    return str(value)


def _fact_name(corpus: Corpus, fact_id: str) -> str:
    fact = corpus.fact_by_id.get(fact_id)
    return fact["name"] if fact else fact_id


def _subject_for_staff(session: Session) -> str:
    """Who is being assessed, worded for staff.

    The stored label addresses the user ("con của bạn"); a handoff speaks
    about them ("con của người dùng").
    """
    if session.subject_type != "OTHER_PERSON":
        return "chính người dùng (tự khai)"
    label = session.subject_label.strip()
    if label.endswith(_SELF_LABEL_SUFFIX):
        label = f"{label[: -len(_SELF_LABEL_SUFFIX)].strip()} của người dùng"
    return f"{label or 'người thân của người dùng'} (người dùng khai hộ)"


def _citation(criterion: ProvenCriterion) -> dict[str, Any]:
    return {
        "atom_id": criterion.atom_id,
        "decision_point": criterion.decision_point,
        "criteria_text": criterion.criteria_text,
        "source_document_id": criterion.source_document_id,
        "authority_scope": criterion.authority_scope,
        "status": "SATISFIED",
        "satisfied_requirements": [condition.model_dump(mode="json") for condition in criterion.conditions],
    }


def _condition_text(requirement: dict[str, Any]) -> str:
    symbol = _OPERATOR_SYMBOLS.get(requirement["operator"], requirement["operator"])
    expected, actual = _shown(requirement["expected_value"]), _shown(requirement["actual_value"])
    text = f"{requirement['name']} {symbol} {expected}: {actual}"
    source = _ORIGIN_NOTE.get(requirement.get("origin"))
    return f"{text} ({source})" if source else text


def _pending_verification(
    corpus: Corpus, session: Session, citations: list[dict[str, Any]], awaiting: list[str]
) -> list[str]:
    """What the nurse should verify, the grounds of the proposal first, each item once."""
    items: list[str] = []
    for citation in citations:
        for requirement in citation["satisfied_requirements"]:
            value = _shown(requirement["actual_value"])
            if requirement.get("origin") == STAFF_ENTRY:
                continue  # staff gave it: there is nothing to verify with the patient
            if requirement.get("origin") == MODEL_ESTIMATE:
                items.append(f"{requirement['name']}: AI ước lượng {value}, chưa xác minh")
            else:
                items.append(f"{requirement['name']}: người dùng khai {value}, cần xác minh nguồn và thời điểm")
    if awaiting:
        items.append(f"{_fact_name(corpus, RESOURCE_COUNT_FACT_ID)}: chỉ nhân viên y tế xác định")
    for fact_id in sorted(session.needs_precision):
        if not is_clinician_only(corpus, fact_id):
            items.append(f"{_fact_name(corpus, fact_id)}: cần số đo chính xác")
    for fact_id in sorted(session.unknown_facts):
        if not is_clinician_only(corpus, fact_id):
            items.append(f"{_fact_name(corpus, fact_id)}: người dùng không trả lời được")
    return list(dict.fromkeys(items))


def vietnam_clock(moment: datetime) -> str:
    """A stored (naive UTC) moment as a handoff reads it in Vietnam."""
    local = moment + _VIETNAM_UTC_OFFSET
    return f"{local:%H} giờ {local:%M} ngày {local:%d/%m/%Y}"


def _alert_sentence(alert: CaseAlert) -> str:
    seen = (
        f"nhân viên y tế đã xác nhận thấy cảnh báo lúc {vietnam_clock(alert.seen_at)}"
        if alert.seen_at is not None
        else "chưa có xác nhận tiếp nhận"
    )
    found = "mô hình ngôn ngữ đọc lời kể nhận thấy" if alert.read_by_model else "sàng lọc tự động phát hiện"
    return (
        f"Đã phát cảnh báo khẩn lúc {vietnam_clock(alert.raised_at)}: {found} "
        f"“{alert.label}” trong lời người dùng; {seen}."
    )


def _situation(corpus: Corpus, session: Session, alert: CaseAlert | None) -> str:
    problems = [
        label
        for concept_id in dict.fromkeys(session.concept_order or sorted(session.concepts))
        if concept_id in session.concepts and (label := concept_display_label(corpus, concept_id))
    ]
    stated = f"Vấn đề người dùng nêu: {', '.join(problems)}." if problems else "Chưa xác định được vấn đề cụ thể."
    situation = f"Người được đánh giá: {_subject_for_staff(session)}. {stated}"
    return f"{situation} {_alert_sentence(alert)}" if alert is not None else situation


def _background(corpus: Corpus, session: Session) -> str:
    # What the patient reported, only (plan P0-04): a clinician-only value in
    # the session is residue nobody was entitled to write, so it is neither a
    # statement, an observation nor an "unknown" of the patient's.
    statements = [
        f"{_fact_name(corpus, fid)}: {_shown(value)}" for fid, value in reported_facts(session, corpus).items()
    ]
    observations = [
        f"{_fact_name(corpus, fid)}: “{text}”"
        for fid, text in session.qualitative_observations.items()
        if not is_clinician_only(corpus, fid)
    ]
    unknown = [_fact_name(corpus, fid) for fid in sorted(session.unknown_facts) if not is_clinician_only(corpus, fid)]
    parts: list[str] = []
    if session.active_profile:
        parts.append(session.active_profile.handoff())
    if statements:
        parts.append("Người dùng cho biết: " + "; ".join(statements) + ".")
    if observations:
        parts.append("Mô tả bằng lời, chưa quy đổi thành số đo: " + "; ".join(observations) + ".")
    if unknown:
        parts.append("Người dùng không trả lời được: " + ", ".join(unknown) + ".")
    count_origin = fact_origins(session).get(RESOURCE_COUNT_FACT_ID)
    if count_origin == MODEL_ESTIMATE:
        # Only when the simulation estimate policy let it decide the case;
        # otherwise the hypothesis stays out of the handoff entirely.
        parts.append(
            f"{_fact_name(corpus, RESOURCE_COUNT_FACT_ID)} do AI ước lượng: {session.resource_count_hypothesis} "
            "(không phải lời khai, nhân viên y tế chưa xác minh; chính sách mô phỏng cho phép dùng để đề xuất)."
        )
    if parts:
        parts.append("Các thông tin trên do người dùng tự khai qua ứng dụng, nhân viên y tế chưa xác minh.")
    if count_origin == STAFF_ENTRY:
        parts.append(
            f"{_fact_name(corpus, RESOURCE_COUNT_FACT_ID)} do nhân viên y tế nhập: {session.staff_resource_count}."
        )
    return " ".join(parts) if parts else "Chưa ghi nhận thông tin nền nào."


def _written_for_another(session: Session, citations: list[dict[str, Any]]) -> list[str]:
    """The complaints the cited criteria are written for, when this case has none of them."""
    if any(fits(citation["atom_id"], session) for citation in citations):
        return []
    return list(dict.fromkeys(label for citation in citations if (label := written_for(citation["atom_id"]))))


def _assessment(
    corpus: Corpus,
    kind: str,
    level: int | None,
    citations: list[dict[str, Any]],
    awaiting: list[str],
    *,
    written_for_another: list[str],
    legacy: bool = False,
) -> str:
    if kind == PROPOSAL:
        # Several criteria can share a condition: each is stated once.
        grounds = "; ".join(
            dict.fromkeys(
                _condition_text(requirement)
                for citation in citations
                for requirement in citation["satisfied_requirements"]
            )
        )
        basis = "Đánh giá chỉ dựa trên lời kể qua ứng dụng"
        if any(
            requirement.get("origin") == STAFF_ENTRY
            for citation in citations
            for requirement in citation["satisfied_requirements"]
        ):
            basis = "Ngoài phần nhân viên y tế nhập, đánh giá chỉ dựa trên lời kể qua ứng dụng"
        return (
            f"AI đề xuất ESI {level}, chờ điều dưỡng thẩm định. "
            f"Căn cứ là tiêu chí phác đồ được chứng minh bởi: {grounds}. "
            f"{basis}, chưa có số đo hay thăm khám tại cơ sở."
        ) + (
            f" Lưu ý: tiêu chí được trích viết cho than phiền “{'”, “'.join(written_for_another)}”, ca này không ghi "
            "nhận vấn đề đó. Các điều kiện nêu trên đúng với ca, nhưng điều dưỡng cần cân nhắc lại mức."
            if written_for_another
            else ""
        )
    if kind == UNVERIFIED_PROPOSAL and legacy:
        return (
            f"Phiên đã ghi mức ESI {level} khi kết thúc, trước khi hệ thống lưu bản ghi căn cứ của từng ca. Căn cứ "
            "của mức này chưa được xác minh và không được dựng lại bằng kho tiêu chí hiện tại. Không dùng mức này "
            "như một đề xuất đã có căn cứ."
        )
    if kind == UNVERIFIED_PROPOSAL:
        return (
            f"Phiên đã ghi mức ESI {level} khi kết thúc, nhưng dữ liệu của ca không còn chỉ ra tiêu chí nào chứng minh "
            "mức này theo quy tắc hiện hành. Không dùng mức này như một đề xuất đã có căn cứ."
        )
    if kind == ALERT_HANDOFF:
        return _ALERT_ASSESSMENT
    note = "Chưa xác lập mức ESI: thông tin đã khai chưa chứng minh đầy đủ tiêu chí nào của phác đồ."
    if awaiting:
        # No level and no numeral: an intake note must not read as a proposal.
        note += (
            " Lời khai đã khớp phần lâm sàng của ít nhất một tiêu chí; tiêu chí đó còn cần trường "
            f"“{_fact_name(corpus, RESOURCE_COUNT_FACT_ID)}”, trường chỉ nhân viên y tế xác định."
        )
    return note


_ALERT_ASSESSMENT = (
    "Cảnh báo dựa trên mô tả hiện tại của người dùng, do bộ sàng lọc tự động phát hiện; đây không phải "
    "một mức ESI. Chưa xác lập mức ESI: trợ lý AI dừng phỏng vấn khi cảnh báo được bật."
)


def _recommendation(kind: str, level: int | None, pending: list[str], alert: CaseAlert | None) -> str:
    to_verify = f" Cần xác minh: {'; '.join(pending)}." if pending else ""
    if kind == ALERT_HANDOFF:
        first = (
            "Đề nghị điều dưỡng trực xác nhận đã nhận cảnh báo ngay và đánh giá theo quy trình khẩn của cơ sở."
            if alert is None or alert.seen_at is None
            else "Đề nghị điều dưỡng phụ trách đánh giá ngay theo quy trình khẩn của cơ sở."
        )
        return f"{first} Ghi lại thời điểm liên hệ và kết quả tiếp nhận.{to_verify}"
    if kind == PROPOSAL and level in (1, 2):
        return f"Đề nghị điều dưỡng trực tiếp nhận ca ngay theo quy trình khẩn của cơ sở và chốt mức ưu tiên.{to_verify}"
    if kind == PROPOSAL:
        return f"Đề nghị điều dưỡng thẩm định đề xuất ESI {level} và chốt mức ưu tiên theo quy trình của cơ sở.{to_verify}"
    if kind == UNVERIFIED_PROPOSAL:
        return f"Đề nghị điều dưỡng đánh giá độc lập và xác lập mức ưu tiên theo quy trình của cơ sở.{to_verify}"
    return f"Đề nghị điều dưỡng tiếp nhận ca và xác lập mức ưu tiên theo quy trình của cơ sở.{to_verify}"


def _handoff(
    corpus: Corpus, session: Session, matched_esi_levels: list[int], *, legacy: bool = False
) -> dict[str, Any]:
    """The handoff of the case's conclusion, before any alert is added.

    ``legacy``: the case concluded before its grounds were recorded. Nothing is
    cited from the loaded corpus; a stored level is named as unverified.
    """
    stored_level = min(matched_esi_levels) if matched_esi_levels else None
    evidence = proven_evidence(corpus, session, stored_level) if stored_level is not None and not legacy else []
    citations = [_citation(criterion) for criterion in evidence]
    if citations:
        kind = PROPOSAL
    elif stored_level is None:
        kind = INTAKE
    else:
        kind = UNVERIFIED_PROPOSAL
    facts = decision_facts(session, corpus)
    awaiting = awaiting_clinician_count(criteria_about(corpus, facts), facts) if kind != PROPOSAL else []
    pending = _pending_verification(corpus, session, citations, awaiting)
    return {
        "sbar_version": SBAR_VERSION,
        "kind": kind,
        "proposed_esi": stored_level if kind == PROPOSAL else None,
        "situation": _situation(corpus, session, None),
        "background": _background(corpus, session),
        "assessment": _assessment(
            corpus, kind, stored_level, citations, awaiting,
            written_for_another=_written_for_another(session, citations), legacy=legacy,
        ),
        "recommendation": _recommendation(kind, stored_level, pending, None),
        "citations": citations,
        "pending_verification": pending,
        "open_alert": None,
    }


def with_alert(handoff: dict[str, Any], alert: CaseAlert | None) -> dict[str, Any]:
    """``handoff`` with the case's current alert, if it has one.

    The alert is live state (who has seen it changes), so it is never part of
    a stored handoff: it is added on every read, the same way for a stored
    and a fresh one. The situation states it; without a proven proposal the
    handoff becomes the alert handoff (Mẫu A).
    """
    result = dict(handoff)
    if alert is None:
        return result
    result["situation"] = f"{handoff['situation']} {_alert_sentence(alert)}"
    result["open_alert"] = {
        "label": alert.label,
        "raised_at": f"{alert.raised_at.isoformat()}Z",
        "seen_at": f"{alert.seen_at.isoformat()}Z" if alert.seen_at is not None else None,
    }
    if handoff["kind"] != PROPOSAL:
        result.update(
            kind=ALERT_HANDOFF,
            proposed_esi=None,
            citations=[],
            assessment=_ALERT_ASSESSMENT,
            recommendation=_recommendation(ALERT_HANDOFF, None, list(handoff["pending_verification"]), alert),
        )
    return result


def conclusion_sbar(*, corpus: Corpus, session: Session, matched_esi_levels: list[int]) -> dict[str, Any]:
    """The handoff to store when a case concludes, against the release it concluded on."""
    return _handoff(corpus, session, matched_esi_levels)


def legacy_sbar(
    *, corpus: Corpus, session: Session, matched_esi_levels: list[int], alert: CaseAlert | None = None
) -> dict[str, Any]:
    """The handoff of a case concluded before its grounds were recorded (plan T16)."""
    return with_alert(_handoff(corpus, session, matched_esi_levels, legacy=True), alert)


def build_simple_agent_sbar(
    *, corpus: Corpus, session: Session, matched_esi_levels: list[int], alert: CaseAlert | None = None
) -> dict[str, Any]:
    """Assemble the nurse handoff for a case from its persisted state.

    ``matched_esi_levels`` is the case's stored proposal: one level, or an
    older row's several, of which the most urgent is the proposal -- the same
    reading as the nurse queue (``esi_from_matched_levels``). ``alert`` is the
    case's current emergency alert, if it was flagged: without a proven
    proposal the handoff is then the alert handoff (Mẫu A).

    For a case still in progress; a concluded case is read from its record.
    """
    return with_alert(_handoff(corpus, session, matched_esi_levels), alert)
