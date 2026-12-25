"""The proof behind an AI proposal, and the check that it holds (plan §6.3).

A proposal used to be a stored number. Its grounds were rebuilt on every read
from whatever corpus the process had loaded, so a later release silently
rewrote what an old handoff said, and nothing re-checked that the stored level
was the one the case's own facts prove.

``DecisionProof`` is the record of one conclusion: which criteria, at which
level, proven by which of the case's facts, against which corpus release, under
which decision policy. ``proven_evidence`` is the one derivation both the proof
and the handoff's citations read, so the grounds a nurse sees are exactly the
grounds that were checked.

``verify_decision_proof`` re-reads every criterion by id and content hash,
re-runs each operator on the recorded value and the case's current value, and
re-derives the level from the case's facts. It answers with problem codes; an
empty answer means verified. A proposal that fails is withheld (see
``src/services/simple_decision_record.py``): the case goes to the nurse as an
intake note, never as an unproven level.

Pure functions: no I/O, no model, no database.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from .corpus import Corpus
from .criterion_scope import ids_to_cite
from .decision import (
    MODEL_ESTIMATE,
    PATIENT_REPORT,
    atom_status,
    decision_facts,
    describe_satisfied_branch,
    fact_origins,
    matches,
)
from .session import Session

#: Bump when a field is added, removed or changes meaning.
PROOF_VERSION = "decision-proof/v1"

# -- problem codes (several may hold at once) ----------------------------------
RELEASE_MISMATCH = "RELEASE_MISMATCH"
"""The proof was made against another corpus release than the one checking it."""
STATE_CHANGED = "STATE_CHANGED"
"""The case's decision facts are not the ones the proof was made from."""
NO_EVIDENCE = "NO_EVIDENCE"
"""A level is proposed, but no criterion is recorded as proving it."""
EVIDENCE_WITHOUT_PROPOSAL = "EVIDENCE_WITHOUT_PROPOSAL"
"""Criteria are recorded as proven, but no level is proposed."""
UNKNOWN_CRITERION = "UNKNOWN_CRITERION"
"""A recorded criterion is not in the release."""
CRITERION_CHANGED = "CRITERION_CHANGED"
"""A recorded criterion's content differs from the release's."""
LEVEL_MISMATCH = "LEVEL_MISMATCH"
"""A recorded criterion does not assign the proposed level."""
NO_PROVEN_CONDITION = "NO_PROVEN_CONDITION"
"""A recorded criterion lists no condition the case actually proved."""
CONDITION_NOT_MET = "CONDITION_NOT_MET"
"""A recorded condition fails its operator, or the case's value differs from the recorded one."""
BRANCH_NOT_SATISFIED = "BRANCH_NOT_SATISFIED"
"""The criterion has no fully satisfied branch on the case's facts."""
ESTIMATE_NOT_ALLOWED = "ESTIMATE_NOT_ALLOWED"
"""A condition is proven by a model estimate the case's policy did not accept."""
WRONG_ORIGIN = "WRONG_ORIGIN"
"""A condition says someone other than its real source gave the value (patient, staff or model)."""
NOT_THE_MOST_URGENT = "NOT_THE_MOST_URGENT"
"""The case's facts prove a more urgent level than the one proposed (P0-06)."""


def _sha256(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def criterion_sha256(atom: dict[str, Any]) -> str:
    """Content fingerprint of one criterion as the release holds it."""
    return _sha256(atom)


def state_sha256(facts: dict[str, Any]) -> str:
    """Fingerprint of the values a criterion may be proven with (``decision_facts``)."""
    return _sha256(facts)


class ProvenCondition(BaseModel):
    """One condition of a satisfied branch, with the value that proved it."""

    model_config = ConfigDict(frozen=True)

    fact_target_id: str
    name: str
    operator: str
    expected_value: Any = None
    actual_value: Any = None
    #: ``PATIENT_REPORT``, ``STAFF_ENTRY`` or ``MODEL_ESTIMATE`` (decision.py).
    origin: str


class ProvenCriterion(BaseModel):
    """One criterion proving the proposed level, as it read when the case concluded."""

    model_config = ConfigDict(frozen=True)

    atom_id: str
    esi_level: int
    decision_point: str | None = None
    source_document_id: str | None = None
    authority_scope: str | None = None
    criteria_text: str | None = None
    criterion_sha256: str
    conditions: tuple[ProvenCondition, ...]


class DecisionProof(BaseModel):
    """What one conclusion of a case rests on."""

    model_config = ConfigDict(frozen=True)

    proof_version: str = PROOF_VERSION
    session_id: str
    release_id: str | None
    corpus_checksum: str | None
    #: The decision policy in force (``fingerprint.DECISION_POLICY_VERSION``).
    policy_version: str | None = None
    status_v2: str | None
    reason_codes: tuple[str, ...] = ()
    proposed_esi: int | None
    evidence: tuple[ProvenCriterion, ...] = ()
    state_sha256: str


def _level(atom: dict[str, Any]) -> int | None:
    effect = atom.get("decision_effect") or {}
    if effect.get("impact", "ASSIGN_ESI") != "ASSIGN_ESI":
        return None
    level = effect.get("candidate_esi")
    return int(level) if isinstance(level, int) else None


def proven_evidence(corpus: Corpus, session: Session, level: int) -> list[ProvenCriterion]:
    """The case's criteria proving ``level``: satisfied, at that level, nothing else.

    Reads the criteria the case recorded as deciding it (``seen_atom_ids``),
    with the same view of the facts the decision used. A criterion written for
    another complaint is left out while one that fits the case remains
    (``criterion_scope``).
    """
    facts = decision_facts(session, corpus)
    origins = fact_origins(session)
    proving = [
        atom_id
        for atom_id in dict.fromkeys(session.seen_atom_ids)
        if (atom := corpus.atom_by_id.get(atom_id)) is not None
        and _level(atom) == level
        and atom_status(atom, facts) == (False, [])
    ]
    evidence: list[ProvenCriterion] = []
    for atom_id in ids_to_cite(proving, session):
        atom = corpus.atom_by_id[atom_id]
        evidence.append(
            ProvenCriterion(
                atom_id=atom_id,
                esi_level=level,
                decision_point=atom.get("decision_point"),
                source_document_id=atom.get("source_document_id"),
                authority_scope=atom.get("authority_scope"),
                criteria_text=(atom.get("retrieval") or {}).get("text"),
                criterion_sha256=criterion_sha256(atom),
                conditions=tuple(
                    ProvenCondition(**condition)
                    for condition in describe_satisfied_branch(atom, facts, corpus, origins=origins)
                ),
            )
        )
    return evidence


def _proven_levels(corpus: Corpus, session: Session) -> set[int]:
    """Every level a criterion the case recorded proves on its facts, excluded levels removed."""
    facts = decision_facts(session, corpus)
    assigned: set[int] = set()
    excluded: set[int] = set()
    for atom_id in dict.fromkeys(session.seen_atom_ids):
        atom = corpus.atom_by_id.get(atom_id)
        if atom is None or atom_status(atom, facts) != (False, []):
            continue
        effect = atom.get("decision_effect") or {}
        level = effect.get("candidate_esi")
        if not isinstance(level, int):
            continue
        (excluded if effect.get("impact") == "EXCLUDE_ESI" else assigned).add(level)
    return assigned - excluded


def build_decision_proof(
    *,
    corpus: Corpus,
    session: Session,
    session_id: str,
    matched_esi_levels: list[int],
    status_v2: str | None,
    status_reasons: list[str] | tuple[str, ...] = (),
    policy_version: str | None = None,
) -> DecisionProof:
    """Record what the case's conclusion rests on, against the loaded release.

    ``matched_esi_levels`` is the stored proposal (one level, or none). The
    proof records the criteria that prove it on the case's own facts; whether
    those are enough is ``verify_decision_proof``'s answer, not this one's.
    """
    level = min(matched_esi_levels) if matched_esi_levels else None
    release = corpus.release
    return DecisionProof(
        session_id=session_id,
        release_id=getattr(release, "release_id", None),
        corpus_checksum=getattr(release, "checksum", None),
        policy_version=policy_version,
        status_v2=status_v2,
        reason_codes=tuple(str(reason) for reason in status_reasons),
        proposed_esi=level,
        evidence=tuple(proven_evidence(corpus, session, level)) if level is not None else (),
        state_sha256=state_sha256(decision_facts(session, corpus)),
    )


def verify_decision_proof(proof: DecisionProof, *, corpus: Corpus, session: Session) -> tuple[str, ...]:
    """Problems with ``proof`` against ``corpus`` and the case's facts; empty means verified.

    Independent of how the proof was made: every criterion is re-read by id
    and hash, every operator re-run on the recorded value and on the case's
    value, every branch re-evaluated, and the level re-derived.
    """
    problems: list[str] = []
    if proof.release_id != getattr(corpus.release, "release_id", None):
        problems.append(RELEASE_MISMATCH)
    facts = decision_facts(session, corpus)
    if proof.state_sha256 != state_sha256(facts):
        problems.append(STATE_CHANGED)
    if proof.proposed_esi is None:
        if proof.evidence:
            problems.append(EVIDENCE_WITHOUT_PROPOSAL)
        return tuple(dict.fromkeys(problems))
    if not proof.evidence:
        problems.append(NO_EVIDENCE)
    origins = fact_origins(session)
    for criterion in proof.evidence:
        atom = corpus.atom_by_id.get(criterion.atom_id)
        if atom is None:
            problems.append(UNKNOWN_CRITERION)
            continue
        if criterion_sha256(atom) != criterion.criterion_sha256:
            problems.append(CRITERION_CHANGED)
        if criterion.esi_level != proof.proposed_esi or _level(atom) != proof.proposed_esi:
            problems.append(LEVEL_MISMATCH)
        if not criterion.conditions:
            problems.append(NO_PROVEN_CONDITION)
        for condition in criterion.conditions:
            fact_id = condition.fact_target_id
            if (
                fact_id not in facts
                or facts[fact_id] != condition.actual_value
                or not matches(condition.actual_value, condition.operator, condition.expected_value)
            ):
                problems.append(CONDITION_NOT_MET)
            if condition.origin != origins.get(fact_id, PATIENT_REPORT):
                problems.append(ESTIMATE_NOT_ALLOWED if condition.origin == MODEL_ESTIMATE else WRONG_ORIGIN)
        if atom_status(atom, facts) != (False, []):
            problems.append(BRANCH_NOT_SATISFIED)
    proven = _proven_levels(corpus, session)
    if proven and min(proven) < proof.proposed_esi:
        problems.append(NOT_THE_MOST_URGENT)
    return tuple(dict.fromkeys(problems))
