"""The grounds shown for a level are about this patient's complaint (criterion_scope.py).

Some criteria name a complaint in their sentence and do not check it: a cut
finger proves "mild abdominal pain requiring only one ED resource". These tests
run on the released corpus.
"""

from __future__ import annotations

import numpy as np
import pytest

from src.simple_agent.agent import SimpleTriageAgent
from src.simple_agent.corpus import Corpus
from src.simple_agent.criterion_scope import _COMPLAINTS, _WRITTEN_FOR, fits, ids_to_cite, written_for
from src.simple_agent.decision import _branches, criteria_by_level, decide_with_staff_count, evaluate_case
from src.simple_agent.proof import build_decision_proof, verify_decision_proof
from src.simple_agent.sbar import PROPOSAL, build_simple_agent_sbar
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

ONE_RESOURCE = "atom:esi_4_one_resource"
MILD_ABDOMINAL_PAIN = "atom:esi_4_mild_abdominal_pain_single_resource"
WORSENING_ABDOMINAL_PAIN = "atom:esi_3_worsening_moderate_pain"

# Facts anybody can have, whatever brings them in.
FOR_ANYBODY = {
    f"fact_target:{name}"
    for name in (
        "pain_severity pain_present resource_count heart_rate systolic_bp diastolic_bp respiratory_rate spo2 "
        "temperature symptom_onset symptom_trend symptom_duration_bucket"
    ).split()
}
# Criteria proven by those facts alone whose sentence names no complaint either, read one by one.
SENTENCE_FOR_ANYBODY = {
    f"atom:{name}"
    for name in """
    esi_1_critical_bradypnea esi_1_critical_hypoxemia_v2 esi_1_extreme_tachypnea esi_1_profound_hypotension
    esi_1_profound_hypotension_tachycardia esi_1_profound_hypoxemia_bradypnea esi_1_profound_hypoxemia_tachypnea
    esi_2_danger_zone_fever_tachypnea esi_2_danger_zone_hypotension_v2 esi_2_danger_zone_hypothermia_tachycardia
    esi_2_danger_zone_hypoxemia_v2 esi_2_danger_zone_tachycardia_v3 esi_2_danger_zone_tachypnea_low_spo2
    esi_2_danger_zone_tachypnea_v2 esi_2_danger_zone_tachypnea_v3 esi_2_extreme_fever_with_tachycardia
    esi_2_extreme_fever_with_tachypnea esi_2_fever_with_hypotension esi_2_fever_with_low_pressure
    esi_2_fever_with_marked_tachycardia esi_2_hypotension_with_tachycardia esi_2_hypotension_with_tachypnea
    esi_2_hypothermia_with_hypotension esi_2_hypoxemia_with_tachycardia esi_2_hypoxemia_with_tachypnea
    esi_2_low_diastolic_pressure_with_tachycardia esi_2_marked_hypoxemia esi_2_severe_pain_with_tachycardia
    esi_2_sudden_tachycardia_hypotension esi_2_uri_severe_pain esi_2_worsening_infection_with_hypotension
    esi_3_borderline_tachycardia_multiple_resources esi_3_low_normal_systolic_pressure_multiple_resources
    esi_3_mild_desaturation_multiple_resources esi_3_moderate_chest_pain_multiple_resources
    esi_3_moderate_tachypnea_multiple_resources esi_3_two_or_more_resources esi_3_uri_multiple_resources
    esi_4_low_pain_normal_oxygen_one_resource esi_4_one_resource esi_5_no_resources
    """.split()
}


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _case(*concepts: str, **facts) -> Session:
    ids = [f"concept:{name}" for name in concepts]
    return Session(
        concepts=set(ids), concept_order=ids, facts={f"fact_target:{name}": value for name, value in facts.items()}
    )


def _cut_finger(corpus: Corpus) -> Session:
    session = _case("laceration", wound_present="YES", pain_severity=2)
    assert decide_with_staff_count(corpus, session, 1) == 4
    return session


def test_every_criterion_provable_by_general_facts_was_read(corpus: Corpus) -> None:
    """A new release with another such criterion has to be read before this passes."""
    general = {
        atom["atom_id"]
        for atom in corpus.protocol_atoms
        for branch in _branches(atom)
        if branch and {condition["fact_target_id"] for condition in branch} <= FOR_ANYBODY
    }
    assert general - _WRITTEN_FOR.keys() == SENTENCE_FOR_ANYBODY


def test_the_table_names_released_criteria_once(corpus: Corpus) -> None:
    names = [name for complaint in _COMPLAINTS for name in complaint.criteria.split()]
    assert len(names) == len(set(names)) == len(_WRITTEN_FOR)
    assert _WRITTEN_FOR.keys() <= corpus.atom_by_id.keys()


def test_a_cut_finger_is_not_explained_by_abdominal_pain(corpus: Corpus) -> None:
    session = _cut_finger(corpus)
    proven = criteria_by_level(evaluate_case(corpus, session)[0])[4]
    assert {ONE_RESOURCE, MILD_ABDOMINAL_PAIN} <= set(proven)

    handoff = build_simple_agent_sbar(corpus=corpus, session=session, matched_esi_levels=[4])
    cited = {citation["atom_id"] for citation in handoff["citations"]}

    assert ONE_RESOURCE in cited
    assert MILD_ABDOMINAL_PAIN not in cited
    assert "viết cho than phiền" not in handoff["assessment"]


def test_abdominal_pain_keeps_the_criterion_written_for_it(corpus: Corpus) -> None:
    session = _case("abdominal_pain", abdominal_pain_present="YES", pain_severity=2)
    assert decide_with_staff_count(corpus, session, 1) == 4

    handoff = build_simple_agent_sbar(corpus=corpus, session=session, matched_esi_levels=[4])

    assert MILD_ABDOMINAL_PAIN in {citation["atom_id"] for citation in handoff["citations"]}


def test_the_level_stands_and_the_handoff_says_whom_its_only_criterion_is_for(corpus: Corpus) -> None:
    """A snake bite: the one proven criterion speaks of abdominal pain. Dropping the level would send it to the back."""
    session = _case("snakebite", bite_or_sting_present="YES", pain_severity=6, symptom_trend="WORSENING")
    proven = criteria_by_level(evaluate_case(corpus, session)[0])
    assert proven == {3: [WORSENING_ABDOMINAL_PAIN]}
    session.seen_atom_ids = proven[3]

    handoff = build_simple_agent_sbar(corpus=corpus, session=session, matched_esi_levels=[3])
    proof = build_decision_proof(
        corpus=corpus, session=session, session_id="case", matched_esi_levels=[3], status_v2="PROPOSED"
    )

    assert (handoff["kind"], handoff["proposed_esi"]) == (PROPOSAL, 3)
    assert "viết cho than phiền “đau bụng, tiêu hóa”, ca này không ghi nhận vấn đề đó" in handoff["assessment"]
    assert [criterion.atom_id for criterion in proof.evidence] == [WORSENING_ABDOMINAL_PAIN]
    assert verify_decision_proof(proof, corpus=corpus, session=session) == ()


def test_the_patient_reads_no_sentence_about_somebody_else(corpus: Corpus) -> None:
    def decided(case: Session) -> list[dict]:
        agent = SimpleTriageAgent(
            corpus=corpus,
            embedder=lambda _text: np.zeros(1536, dtype=np.float32),
            understanding_fn=lambda toolbox, _message: toolbox.finish_turn(intent="TRIAGE", patient_wants_to_stop=True),
            confirmation_classifier=lambda _message: True,
            phraser=lambda kind, _context: kind,
        )
        session = agent.sessions["case"]
        session.concepts, session.concept_order, session.facts = case.concepts, case.concept_order, case.facts
        decision = agent.process_turn("case", "tôi muốn dừng ở đây")["decision"]
        if decision["action"] == "ASK_CONFIRMATION":
            decision = agent.process_turn("case", "đúng rồi")["decision"]
        assert decision["action"] == "RETURN_MATCH"
        return decision["matched_atoms"]

    # Severe pain proves ESI 2 for anybody, and with it sentences written for the abdomen.
    knee = decided(_case("knee_pain", joint_pain_present="YES", pain_severity=9))
    assert "atom:esi_2_uri_severe_pain" in {atom["atom_id"] for atom in knee}
    assert not [atom for atom in knee if "abdominal" in atom["criteria_text"]]

    [bite] = decided(_case("snakebite", bite_or_sting_present="YES", pain_severity=6, symptom_trend="WORSENING"))
    assert (bite["atom_id"], bite["criteria_text"]) == (WORSENING_ABDOMINAL_PAIN, None)
    assert bite["satisfied_requirements"]


def test_a_complaint_is_matched_on_whole_words() -> None:
    oral = "atom:esi_2_severe_worsening_oral_pain"
    assert written_for(oral) == "đau răng miệng, hàm mặt"
    assert not fits(oral, _case("behavioral_change", pain_severity=9))
    assert fits(oral, _case("oral_swelling"))
    # A finding counts when the patient said yes to it, not when they were asked.
    assert not fits(oral, _case(oral_pain_present="NO"))
    assert fits(oral, _case(oral_pain_present="YES"))


def test_grounds_are_never_left_empty() -> None:
    session = _case("snakebite")
    assert ids_to_cite([WORSENING_ABDOMINAL_PAIN], session) == [WORSENING_ABDOMINAL_PAIN]
    assert ids_to_cite([MILD_ABDOMINAL_PAIN, ONE_RESOURCE], session) == [ONE_RESOURCE]
    assert ids_to_cite([], session) == []
