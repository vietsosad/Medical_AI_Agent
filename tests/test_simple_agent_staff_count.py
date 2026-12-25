"""The resource count staff enter for a finished case (decision.py, ``decide_with_staff_count``).

ESI 3-5 is settled by how many kinds of resource a case will need: a judgment
the patient cannot give and the AI may not. These tests run on the released
corpus: what waits for the count, what a count decides, and whose value the
proof and the handoff say it was.
"""

from __future__ import annotations

import pytest

from src.simple_agent.decision import (
    PATIENT_REPORT,
    STAFF_ENTRY,
    awaits_staff_count,
    decide_with_staff_count,
    decision_facts,
    reported_facts,
)
from src.simple_agent.persistence import deserialize_session, serialize_session
from src.simple_agent.proof import WRONG_ORIGIN, build_decision_proof, verify_decision_proof
from src.simple_agent.sbar import PROPOSAL, build_simple_agent_sbar
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

COUNT = "fact_target:resource_count"
ABDOMINAL_PAIN = "fact_target:abdominal_pain_present"
BY_COUNT = {
    0: (5, "atom:esi_5_zero_resource_abdominal_case"),
    1: (4, "atom:esi_4_single_resource_abdominal_case"),
    2: (3, "atom:esi_3_multi_resource_abdominal_case"),
    4: (3, "atom:esi_3_multi_resource_abdominal_case"),
}


@pytest.fixture(scope="module")
def corpus():
    return load_corpus_from_sql_bundle()


def test_danger_zone_vital_signs_wait_for_the_count_and_reach_esi_2(corpus) -> None:
    """ESI decision point C: a fast breathing rate raises a case only once two resources are expected."""
    session = Session(facts={"fact_target:temperature": 38.4, "fact_target:respiratory_rate": 22})

    assert awaits_staff_count(corpus, session)
    assert decide_with_staff_count(corpus, session, 2) == 2
    assert "atom:esi_2_danger_zone_tachypnea" in session.seen_atom_ids


def _abdominal_pain(**changes) -> Session:
    """An interview that ended with nothing missing but the count."""
    return Session(
        concepts={"concept:abdominal_pain"},
        concept_order=["concept:abdominal_pain"],
        facts={ABDOMINAL_PAIN: "YES"},
        seen_atom_ids=sorted({atom_id for _level, atom_id in BY_COUNT.values()}),
        **changes,
    )


def _proof(corpus, session: Session, level: int):
    return build_decision_proof(
        corpus=corpus, session=session, session_id="case-1", matched_esi_levels=[level], status_v2="PROPOSED"
    )


@pytest.mark.parametrize("count", sorted(BY_COUNT))
def test_the_count_decides_the_level_and_the_proof_says_who_gave_it(corpus, count: int) -> None:
    session = _abdominal_pain()
    assert awaits_staff_count(corpus, session)

    level = decide_with_staff_count(corpus, session, count)

    expected_level, criterion_id = BY_COUNT[count]
    assert level == expected_level
    proof = _proof(corpus, session, level)
    assert verify_decision_proof(proof, corpus=corpus, session=session) == ()
    criterion = next(item for item in proof.evidence if item.atom_id == criterion_id)
    assert {condition.fact_target_id: condition.origin for condition in criterion.conditions} == {
        ABDOMINAL_PAIN: PATIENT_REPORT,
        COUNT: STAFF_ENTRY,
    }


def test_the_count_is_never_something_the_patient_said(corpus) -> None:
    session = _abdominal_pain()
    level = decide_with_staff_count(corpus, session, 1)

    assert COUNT not in session.facts and COUNT not in reported_facts(session, corpus)
    assert decision_facts(session, corpus)[COUNT] == 1
    sbar = build_simple_agent_sbar(corpus=corpus, session=session, matched_esi_levels=[level])
    name = corpus.fact_by_id[COUNT]["name"]
    assert (sbar["kind"], sbar["proposed_esi"]) == (PROPOSAL, 4)
    assert f"{name} = 1: 1 (nhân viên y tế nhập)" in sbar["assessment"]
    assert f"{name} do nhân viên y tế nhập: 1." in sbar["background"]
    # Staff gave it, so nobody has to verify it; the patient's part still needs that.
    assert not [item for item in sbar["pending_verification"] if item.startswith(name)]
    assert len(sbar["pending_verification"]) == 1


def test_a_corrected_count_decides_again_and_the_first_one_leaves_no_trace(corpus) -> None:
    session = _abdominal_pain()
    assert decide_with_staff_count(corpus, session, 1) == 4
    assert awaits_staff_count(corpus, session)  # staff may still correct it

    level = decide_with_staff_count(corpus, session, 2)

    assert level == 3
    cited = {criterion.atom_id for criterion in _proof(corpus, session, level).evidence}
    assert BY_COUNT[2][1] in cited and BY_COUNT[1][1] not in cited


def test_a_case_the_patient_already_proved_does_not_wait_for_a_count(corpus) -> None:
    """The count sorts ESI 3-5 only: it can never lower a level the report proves."""
    session = _abdominal_pain()
    session.facts.update({"fact_target:respiratory_rate": 26, "fact_target:spo2": 92})

    assert not awaits_staff_count(corpus, session)
    assert decide_with_staff_count(corpus, session, 0) == 2


def test_a_case_with_no_clinical_match_does_not_wait_for_a_count(corpus) -> None:
    """A count alone would name a level that nothing in the case supports."""
    assert not awaits_staff_count(corpus, Session())
    assert not awaits_staff_count(corpus, Session(concepts={"concept:arm_pain"}, concept_order=["concept:arm_pain"]))


def test_the_staff_count_replaces_the_models_estimate(corpus) -> None:
    session = _abdominal_pain(
        resource_count_estimated=True, resource_count_hypothesis=2, resource_count_hypothesis_used=True
    )
    assert decision_facts(session, corpus)[COUNT] == 2
    assert awaits_staff_count(corpus, session)

    level = decide_with_staff_count(corpus, session, 0)

    assert level == 5
    origins = {c.origin for item in _proof(corpus, session, level).evidence for c in item.conditions}
    assert origins <= {PATIENT_REPORT, STAFF_ENTRY}


def test_a_proof_that_credits_the_patient_with_the_count_fails(corpus) -> None:
    session = _abdominal_pain()
    proof = _proof(corpus, session, decide_with_staff_count(corpus, session, 1))
    [criterion, *others] = proof.evidence
    relabelled = tuple(condition.model_copy(update={"origin": PATIENT_REPORT}) for condition in criterion.conditions)
    forged = proof.model_copy(update={"evidence": (criterion.model_copy(update={"conditions": relabelled}), *others)})

    assert WRONG_ORIGIN in verify_decision_proof(forged, corpus=corpus, session=session)


def test_the_count_is_stored_with_the_case_and_stays_with_its_subject(corpus) -> None:
    session = _abdominal_pain()
    decide_with_staff_count(corpus, session, 1)

    restored = deserialize_session(serialize_session(session))
    assert restored.staff_resource_count == 1

    restored.switch_subject("OTHER_PERSON", "mẹ của bạn")
    assert restored.staff_resource_count is None
    restored.switch_subject("SELF")
    assert restored.staff_resource_count == 1
