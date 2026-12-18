"""DecisionProof and its independent check (plan §6.3, P0-07).

The proof records which criteria prove the proposed level on which of the
case's facts, against which release; the check re-reads each criterion by id
and content hash, re-runs each operator and re-derives the level. These tests
run on the real released corpus.
"""

from __future__ import annotations

import copy
import dataclasses

import pytest

from src.simple_agent.decision import MODEL_ESTIMATE
from src.simple_agent.proof import (
    BRANCH_NOT_SATISFIED,
    CONDITION_NOT_MET,
    CRITERION_CHANGED,
    ESTIMATE_NOT_ALLOWED,
    EVIDENCE_WITHOUT_PROPOSAL,
    LEVEL_MISMATCH,
    NO_EVIDENCE,
    NOT_THE_MOST_URGENT,
    PROOF_VERSION,
    RELEASE_MISMATCH,
    STATE_CHANGED,
    UNKNOWN_CRITERION,
    build_decision_proof,
    verify_decision_proof,
)
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

TACHYPNEA_LOW_SPO2 = "atom:esi_2_danger_zone_tachypnea_low_spo2"


@pytest.fixture(scope="module")
def corpus():
    return load_corpus_from_sql_bundle()


def _breathless() -> Session:
    return Session(
        concepts={"concept:shortness_of_breath"},
        concept_order=["concept:shortness_of_breath"],
        facts={"fact_target:respiratory_rate": 26, "fact_target:spo2": 92},
        seen_atom_ids=[TACHYPNEA_LOW_SPO2],
    )


def _proof(corpus, session: Session, levels: list[int], status: str = "PROPOSED"):
    return build_decision_proof(
        corpus=corpus, session=session, session_id="case-1", matched_esi_levels=levels, status_v2=status
    )


def test_a_proven_level_records_its_criterion_and_the_values_that_proved_it(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])

    assert verify_decision_proof(proof, corpus=corpus, session=_breathless()) == ()
    assert (proof.proof_version, proof.proposed_esi, proof.release_id) == (PROOF_VERSION, 2, corpus.release.release_id)
    [criterion] = proof.evidence
    assert (criterion.atom_id, criterion.esi_level) == (TACHYPNEA_LOW_SPO2, 2)
    assert {condition.fact_target_id: condition.actual_value for condition in criterion.conditions} == {
        "fact_target:respiratory_rate": 26,
        "fact_target:spo2": 92,
    }
    assert {condition.origin for condition in criterion.conditions} == {"PATIENT_REPORT"}


def test_a_conclusion_without_a_level_needs_no_evidence(corpus) -> None:
    proof = _proof(corpus, Session(), [], status="INSUFFICIENT_EVIDENCE")

    assert (proof.proposed_esi, proof.evidence) == (None, ())
    assert verify_decision_proof(proof, corpus=corpus, session=Session()) == ()


def test_a_level_nothing_proves_fails(corpus) -> None:
    proof = _proof(corpus, Session(), [2])

    assert verify_decision_proof(proof, corpus=corpus, session=Session()) == (NO_EVIDENCE,)


def test_a_less_urgent_level_than_the_facts_prove_fails(corpus) -> None:
    """P0-06: the proposal is the most urgent proven level, never another."""
    problems = verify_decision_proof(_proof(corpus, _breathless(), [3]), corpus=corpus, session=_breathless())

    assert NO_EVIDENCE in problems and NOT_THE_MOST_URGENT in problems


def test_facts_changed_after_the_proof_fail_it(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])
    later = _breathless()
    later.facts["fact_target:spo2"] = 97

    problems = verify_decision_proof(proof, corpus=corpus, session=later)

    assert {STATE_CHANGED, CONDITION_NOT_MET, BRANCH_NOT_SATISFIED} <= set(problems)


def test_a_rewritten_criterion_or_another_release_fails_the_proof(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])
    later = copy.copy(corpus)
    later.atom_by_id = dict(corpus.atom_by_id)
    atom = copy.deepcopy(corpus.atom_by_id[TACHYPNEA_LOW_SPO2])
    atom["retrieval"]["text"] = "Criterion text rewritten in a later release."
    later.atom_by_id[TACHYPNEA_LOW_SPO2] = atom
    later.release = dataclasses.replace(corpus.release, release_id="simple-corpus-000000000000")

    assert verify_decision_proof(proof, corpus=later, session=_breathless()) == (RELEASE_MISMATCH, CRITERION_CHANGED)


def test_a_criterion_missing_from_the_release_fails_the_proof(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])
    later = copy.copy(corpus)
    later.atom_by_id = {key: value for key, value in corpus.atom_by_id.items() if key != TACHYPNEA_LOW_SPO2}

    assert UNKNOWN_CRITERION in verify_decision_proof(proof, corpus=later, session=_breathless())


def test_a_tampered_proof_is_caught_condition_by_condition(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])
    [criterion] = proof.evidence
    conditions = list(criterion.conditions)
    conditions[0] = conditions[0].model_copy(update={"actual_value": 40, "origin": MODEL_ESTIMATE})
    forged = proof.model_copy(
        update={"evidence": (criterion.model_copy(update={"conditions": tuple(conditions), "esi_level": 1}),)}
    )

    problems = set(verify_decision_proof(forged, corpus=corpus, session=_breathless()))

    assert {CONDITION_NOT_MET, ESTIMATE_NOT_ALLOWED, LEVEL_MISMATCH} <= problems


def test_evidence_without_a_proposal_fails(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])
    forged = proof.model_copy(update={"proposed_esi": None})

    assert EVIDENCE_WITHOUT_PROPOSAL in verify_decision_proof(forged, corpus=corpus, session=_breathless())


def test_the_proof_serialises_and_reads_back_unchanged(corpus) -> None:
    proof = _proof(corpus, _breathless(), [2])

    restored = type(proof).model_validate(proof.model_dump(mode="json"))

    assert restored == proof
    assert verify_decision_proof(restored, corpus=corpus, session=_breathless()) == ()
