"""Each case's conclusion, verified once and read back as it was (plan P0-07, §6.3).

The nurse detail, the patient detail and the PDF used to rebuild a concluded
case's handoff from the corpus the process had loaded at read time. Swapping
the release rewrote history, and nothing re-checked that the stored level was
the one the case's facts prove.

Now, in the transaction where a case concludes:

1. ``conclude`` builds the ``DecisionProof`` against the release the case
   concluded on and verifies it independently. A proposal that fails is
   withheld: the case goes to the nurse as an intake note with the reason
   ``PROOF_NOT_VERIFIED``, never as an unproven level.
2. ``stage_decision_record`` stores the proof and the handoff built from it in
   the append-only ``simple_agent_decision_records``.

A finished case can be missing nothing but the resource count, which only
staff may give. When a nurse enters it, ``conclude_with_staff_count`` has the
same criteria decide again, under the same verification, and the result is the
case's next record version; the AI's own conclusion stays as it was stored.

On read, ``render_handoff`` returns the stored handoff with the live alert
added, and says where it came from (``record``):

- ``DECISION_RECORD``: the stored handoff, its content hash re-checked;
- ``NO_RECORD``: a case concluded before records existed, or whose record
  fails its hash. Its stored level is named as unverified and nothing is cited:
  grounds are never rebuilt from today's corpus (plan T16);
- ``IN_PROGRESS``: no conclusion yet, so nothing to record; the note is built
  from the case's state and can cite nothing, since only a conclusion stores a
  level.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.db_models import SimpleAgentChatSession, SimpleAgentDecisionRecord, utc_iso
from src.simple_agent.corpus import Corpus
from src.simple_agent.decision import decide_with_staff_count
from src.simple_agent.fingerprint import DECISION_POLICY_VERSION
from src.simple_agent.outcome import (
    INSUFFICIENT_EVIDENCE,
    NO_PROVEN_CRITERION,
    PROOF_NOT_VERIFIED,
    PROPOSED,
    RESOURCE_COUNT_ENTERED,
)
from src.simple_agent.proof import DecisionProof, build_decision_proof, verify_decision_proof
from src.simple_agent.sbar import (
    CaseAlert,
    build_simple_agent_sbar,
    conclusion_sbar,
    legacy_sbar,
    vietnam_clock,
    with_alert,
)
from src.simple_agent.session import Session

_TERMINAL_ACTIONS = frozenset({"RETURN_MATCH", "RETURN_INCOMPLETE"})

# -- verification outcomes ------------------------------------------------------
VERIFIED = "VERIFIED"
"""A proposal whose proof checked out."""
PROPOSAL_WITHHELD = "PROPOSAL_WITHHELD"
"""A proposal whose proof failed: withheld, the case handed over without a level."""
NO_PROPOSAL = "NO_PROPOSAL"
"""The conclusion proposed no level; there was nothing to prove."""

# -- where a rendered handoff came from -------------------------------------------
FROM_RECORD = "DECISION_RECORD"
NO_RECORD = "NO_RECORD"
IN_PROGRESS = "IN_PROGRESS"


def content_sha256(proof: dict[str, Any], sbar: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"proof": proof, "sbar": sbar}, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Conclusion:
    """A case's conclusion, verified, ready to be stored with it."""

    proof: DecisionProof
    problems: tuple[str, ...]
    withheld_esi: int | None
    sbar: dict[str, Any]

    @property
    def verification_status(self) -> str:
        if self.withheld_esi is not None:
            return PROPOSAL_WITHHELD
        return VERIFIED if self.proof.proposed_esi is not None else NO_PROPOSAL


def conclude(
    *, result: dict[str, Any], engine_session: Session, corpus: Corpus, session_id: str
) -> Conclusion | None:
    """Verify a concluding turn's proposal; ``None`` when the turn does not conclude.

    Mutates ``result["decision"]`` when the proposal is withheld, so the reply,
    the stored turn and the case all say the same thing: no level, status
    ``INSUFFICIENT_EVIDENCE``, reason ``PROOF_NOT_VERIFIED``.
    """
    decision = result["decision"]
    if decision.get("action") not in _TERMINAL_ACTIONS:
        return None
    conclusion = _verified(
        levels=[int(level) for level in decision.get("matched_esi_levels") or []],
        status_v2=decision.get("status_v2"),
        reasons=[str(reason) for reason in decision.get("status_reasons") or []],
        engine_session=engine_session,
        corpus=corpus,
        session_id=session_id,
    )
    if conclusion.withheld_esi is not None:
        decision.update(
            matched_esi_levels=[],
            matched_atoms=[],
            status_v2=conclusion.proof.status_v2,
            status_reasons=list(conclusion.proof.reason_codes),
        )
    return conclusion


def conclude_with_staff_count(
    *, engine_session: Session, corpus: Corpus, session_id: str, resource_count: int
) -> Conclusion:
    """Decide a finished case again with the resource count staff entered, and verify the result.

    No model is called and nothing the patient said changes. ``engine_session``
    keeps the count and the criteria that decided, for the caller to store.
    """
    level = decide_with_staff_count(corpus, engine_session, resource_count)
    return _verified(
        levels=[level] if level is not None else [],
        status_v2=PROPOSED if level is not None else INSUFFICIENT_EVIDENCE,
        reasons=[RESOURCE_COUNT_ENTERED] if level is not None else [NO_PROVEN_CRITERION, RESOURCE_COUNT_ENTERED],
        engine_session=engine_session,
        corpus=corpus,
        session_id=session_id,
    )


def _verified(
    *,
    levels: list[int],
    status_v2: str | None,
    reasons: list[str],
    engine_session: Session,
    corpus: Corpus,
    session_id: str,
) -> Conclusion:
    """The conclusion with its proof checked; a level whose proof fails is withheld."""

    def prove(levels: list[int], status_v2: str | None, reasons: list[str]) -> DecisionProof:
        return build_decision_proof(
            corpus=corpus,
            session=engine_session,
            session_id=session_id,
            matched_esi_levels=levels,
            status_v2=status_v2,
            status_reasons=reasons,
            policy_version=DECISION_POLICY_VERSION,
        )

    proof = prove(levels, status_v2, reasons)
    problems = verify_decision_proof(proof, corpus=corpus, session=engine_session)
    withheld: int | None = None
    if proof.proposed_esi is not None and problems:
        withheld = proof.proposed_esi
        proof = prove([], INSUFFICIENT_EVIDENCE, [*reasons, PROOF_NOT_VERIFIED])
    return Conclusion(
        proof=proof,
        problems=problems,
        withheld_esi=withheld,
        sbar=conclusion_sbar(
            corpus=corpus,
            session=engine_session,
            matched_esi_levels=[proof.proposed_esi] if proof.proposed_esi is not None else [],
        ),
    )


async def stage_decision_record(
    db: AsyncSession, session_id: str, conclusion: Conclusion
) -> SimpleAgentDecisionRecord:
    """Add the conclusion's record to the caller's transaction; a later one is a new version."""
    latest = (
        await db.execute(
            select(func.max(SimpleAgentDecisionRecord.version)).where(SimpleAgentDecisionRecord.session_id == session_id)
        )
    ).scalar()
    proof = conclusion.proof.model_dump(mode="json")
    row = SimpleAgentDecisionRecord(
        session_id=session_id,
        version=int(latest or 0) + 1,
        proof_version=conclusion.proof.proof_version,
        release_id=conclusion.proof.release_id,
        corpus_checksum=conclusion.proof.corpus_checksum,
        policy_version=conclusion.proof.policy_version,
        status_v2=conclusion.proof.status_v2,
        proposed_esi=conclusion.proof.proposed_esi,
        verification_status=conclusion.verification_status,
        verification_problems=list(conclusion.problems),
        proof=proof,
        sbar=conclusion.sbar,
        content_sha256=content_sha256(proof, conclusion.sbar),
    )
    db.add(row)
    return row


async def latest_decision_record(db: AsyncSession, session_id: str) -> SimpleAgentDecisionRecord | None:
    return (
        await db.execute(
            select(SimpleAgentDecisionRecord)
            .where(SimpleAgentDecisionRecord.session_id == session_id)
            .order_by(SimpleAgentDecisionRecord.version.desc())
            .limit(1)
        )
    ).scalars().first()


def _record_note(source: str, row: SimpleAgentDecisionRecord | None) -> str:
    """One sentence saying where the handoff came from, the same on every channel."""
    if source == FROM_RECORD and row is not None:
        entered = RESOURCE_COUNT_ENTERED in ((row.proof or {}).get("reason_codes") or [])
        moment = "sau khi nhân viên y tế nhập số nguồn lực" if entered else "lúc AI kết luận"
        made = (
            f"Bản ghi {moment} (phiên bản {row.version}, {vietnam_clock(row.recorded_at)}), "
            f"theo bộ tiêu chí {row.release_id or 'không rõ'}"
        )
        if row.verification_status == VERIFIED:
            return f"{made}; căn cứ đã được kiểm chứng. Đổi bộ tiêu chí sau đó không làm thay đổi phiếu này."
        if row.verification_status == PROPOSAL_WITHHELD:
            return f"{made}. Mức AI tính ra không qua bước kiểm chứng căn cứ nên không được đề xuất."
        return f"{made}; AI không đề xuất mức ESI."
    if source == NO_RECORD:
        return (
            "Chưa xác minh: ca kết thúc khi chưa có bản ghi căn cứ của từng ca, hoặc bản ghi không còn nguyên vẹn. "
            "Căn cứ không được dựng lại bằng bộ tiêu chí hiện tại."
        )
    return "Phiếu tạm: ca chưa kết thúc, AI chưa có kết luận."


def _intact(row: SimpleAgentDecisionRecord) -> bool:
    return content_sha256(row.proof or {}, row.sbar or {}) == row.content_sha256


def render_handoff(
    *,
    chat: SimpleAgentChatSession,
    record: SimpleAgentDecisionRecord | None,
    engine_session: Session,
    corpus: Corpus,
    alert: CaseAlert | None,
) -> dict[str, Any]:
    """The case's handoff as every channel shows it, with where it came from."""
    if record is not None and _intact(record):
        handoff = with_alert(record.sbar, alert)
        handoff["record"] = {
            "source": FROM_RECORD,
            "version": record.version,
            "recorded_at": utc_iso(record.recorded_at),
            "release_id": record.release_id,
            "verification": record.verification_status,
            "note": _record_note(FROM_RECORD, record),
        }
        return handoff
    if chat.status == "COMPLETED":
        handoff = legacy_sbar(
            corpus=corpus, session=engine_session, matched_esi_levels=list(chat.matched_esi_levels or []), alert=alert
        )
        handoff["record"] = {
            "source": NO_RECORD,
            "version": None,
            "recorded_at": None,
            "release_id": chat.corpus_release_id,
            "verification": "UNVERIFIED",
            "note": _record_note(NO_RECORD, None),
        }
        return handoff
    handoff = build_simple_agent_sbar(
        corpus=corpus, session=engine_session, matched_esi_levels=list(chat.matched_esi_levels or []), alert=alert
    )
    handoff["record"] = {
        "source": IN_PROGRESS,
        "version": None,
        "recorded_at": None,
        "release_id": chat.corpus_release_id,
        "verification": None,
        "note": _record_note(IN_PROGRESS, None),
    }
    return handoff
