"""Regressions for the P0 findings of the agent optimisation plan (§3.1).

Each test reproduces one finding with controlled inputs: the versioned SQL
corpus bundle, a zero embedding and stub model seams -- no network, no LLM.
They encode the behaviour the plan requires, so on the surveyed baseline
(b7778db) each one fails on its assertion, for the reason the plan gives.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pytest

from src.simple_agent.agent import SimpleTriageAgent
from src.simple_agent.decision import MODEL_ESTIMATE, decision_facts, evaluate_atoms
from src.simple_agent.emergency_screen import screen_patient_message
from src.simple_agent.sbar import build_simple_agent_sbar
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import AgentToolbox

RESOURCE_COUNT = "fact_target:resource_count"
HEART_RATE = "fact_target:heart_rate"
TACHYPNEA_LOW_SPO2 = "atom:esi_2_danger_zone_tachypnea_low_spo2"
# The four criteria that the plan's two-turn counterexample matched on an
# empty session (§3.1, P0-02): every one is a single optional condition.
OPTIONAL_ONLY_ATOMS = (
    "atom:esi_4_one_resource",
    "atom:esi_3_uri_multiple_resources",
    "atom:esi_5_no_resources",
    "atom:esi_3_two_or_more_resources",
)


def open_finding(finding: str) -> pytest.MarkDecorator:
    """Strict xfail on the assertion: the finding is reproduced, not yet closed.

    The fix that closes ``finding`` removes the marker in the same commit; a
    strict marker left behind turns that commit red (XPASS), so it cannot be
    forgotten.
    """
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"{finding} is open on the baseline")


def _zero(_: str) -> np.ndarray:
    return np.zeros(1536, dtype=np.float32)


@pytest.fixture(scope="module")
def corpus():
    return load_corpus_from_sql_bundle()


def _clinical_state(session: Session) -> dict[str, Any]:
    return {
        "facts": dict(session.facts),
        "qualitative_observations": dict(session.qualitative_observations),
        "unknown_facts": set(session.unknown_facts),
        "needs_precision": set(session.needs_precision),
    }


# -- P0-01: a knowledge question must not cancel a current emergency ----------


@pytest.mark.parametrize("emergency", ["Tôi đang khó thở dữ dội.", "Tôi đang đau thắt ngực."])
@pytest.mark.parametrize("order", ["question_after", "question_before"])
def test_p0_01_a_term_question_in_another_sentence_keeps_the_alarm(emergency: str, order: str) -> None:
    question = "Chỉ số SpO2 là gì?"
    message = f"{emergency} {question}" if order == "question_after" else f"{question} {emergency}"

    assert screen_patient_message(emergency) is not None  # the control still fires
    signal = screen_patient_message(message)

    assert signal is not None
    assert signal.kind == "EMERGENCY"


def test_p0_01_history_in_one_sentence_does_not_silence_a_current_event_in_another() -> None:
    signal = screen_patient_message("Năm ngoái tôi bị ngất một lần. Con tôi co giật.")

    assert signal is not None
    assert signal.rule_id == "SA_SCREEN_SEIZURE_V1"


# -- P0-02: no criterion is satisfied by an empty session ---------------------


def test_p0_02_an_empty_session_supports_no_criterion(corpus) -> None:
    supported, _missing, _excluded = evaluate_atoms(list(corpus.atom_by_id.values()), {})

    assert [atom["atom_id"] for atom in supported] == []


@pytest.mark.parametrize("atom_id", OPTIONAL_ONLY_ATOMS)
def test_p0_02_an_optional_only_branch_needs_an_authoritative_value(corpus, atom_id: str) -> None:
    supported, _missing, _excluded = evaluate_atoms([corpus.atom_by_id[atom_id]], {})

    assert supported == []


def _stopped_and_confirmed_agent(
    corpus, resource_estimate: int | None, *, allow_resource_estimate_for_esi: bool = False
) -> SimpleTriageAgent:
    """The §3.1 counterexample: concept:arm_pain kept, the patient stops, then confirms."""

    def understanding(toolbox: AgentToolbox, _message: str) -> None:
        toolbox.finish_turn(intent="TRIAGE", patient_wants_to_stop=True, confirmed_ready=True)

    agent = SimpleTriageAgent(
        corpus=corpus,
        embedder=_zero,
        understanding_fn=understanding,
        phraser=lambda kind, _ctx: kind,
        resource_estimator=lambda *_args: resource_estimate,
        confirmation_classifier=lambda _message: True,
        allow_resource_estimate_for_esi=allow_resource_estimate_for_esi,
    )
    session = agent.sessions["counterexample"]
    session.concepts.add("concept:arm_pain")
    session.concept_order.append("concept:arm_pain")
    return agent


def test_p0_02_the_two_turn_counterexample_proposes_no_level(corpus) -> None:
    agent = _stopped_and_confirmed_agent(corpus, resource_estimate=None)

    first = agent.process_turn("counterexample", "thôi, tôi không muốn trả lời nữa")
    second = agent.process_turn("counterexample", "đúng rồi, bạn đánh giá đi")

    assert first["decision"]["action"] == "ASK_CONFIRMATION"
    assert agent.sessions["counterexample"].facts == {}
    assert second["decision"]["matched_esi_levels"] == []
    assert second["decision"]["action"] != "RETURN_MATCH"


# -- P0-03: the model cannot write outside its authority ----------------------


def _toolbox(corpus, session: Session | None = None) -> AgentToolbox:
    return AgentToolbox(corpus, session or Session(), embed=_zero)


def test_p0_03_a_clinician_only_field_is_refused_on_a_new_session(corpus) -> None:
    toolbox = _toolbox(corpus)

    result = toolbox.dispatch("record_fact", {"fact_target_id": RESOURCE_COUNT, "value": 1})

    assert result["ok"] is False
    assert RESOURCE_COUNT not in toolbox.session.facts


def test_p0_03_nothing_is_written_after_finish_turn(corpus) -> None:
    session = Session(last_question=HEART_RATE)  # granted: the question being answered
    toolbox = _toolbox(corpus, session)

    toolbox.dispatch("finish_turn", {"intent": "TRIAGE"})
    result = toolbox.dispatch("record_fact", {"fact_target_id": HEART_RATE, "value": 92})

    assert result["ok"] is False
    assert HEART_RATE not in session.facts


def test_p0_03_a_batch_refuses_the_clinician_only_item_and_keeps_the_rest(corpus) -> None:
    session = Session(last_question=HEART_RATE)
    toolbox = _toolbox(corpus, session)

    result = toolbox.dispatch(
        "record_facts",
        {"items": [{"fact_target_id": RESOURCE_COUNT, "value": 2}, {"fact_target_id": HEART_RATE, "value": 92}]},
    )

    outcome = {item["fact_target_id"]: item["ok"] for item in result["results"]}
    assert outcome == {RESOURCE_COUNT: False, HEART_RATE: True}
    assert session.facts == {HEART_RATE: 92}


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("record_qualitative_observation", {"fact_target_id": RESOURCE_COUNT, "observation": "chắc phải chụp phim"}),
        ("mark_fact_unknown", {"fact_target_id": RESOURCE_COUNT}),
    ],
)
def test_p0_03_every_other_write_to_a_clinician_only_field_is_refused(corpus, tool: str, arguments: dict) -> None:
    toolbox = _toolbox(corpus)
    before = _clinical_state(toolbox.session)

    result = toolbox.dispatch(tool, arguments)

    assert result["ok"] is False
    assert _clinical_state(toolbox.session) == before


def test_p0_03_a_fact_id_never_granted_this_turn_is_refused(corpus) -> None:
    toolbox = _toolbox(corpus)  # nothing searched, nothing pending, no concept

    result = toolbox.dispatch("record_fact", {"fact_target_id": HEART_RATE, "value": 92})

    assert result["ok"] is False
    assert HEART_RATE not in toolbox.session.facts


# -- P0-04: the model's resource estimate is not a patient statement ----------


def test_p0_04_the_resource_estimate_never_lands_in_patient_facts(corpus) -> None:
    agent = _stopped_and_confirmed_agent(corpus, resource_estimate=1)

    agent.process_turn("counterexample", "thôi, tôi không muốn trả lời nữa")
    second = agent.process_turn("counterexample", "đúng rồi, bạn đánh giá đi")

    session = agent.sessions["counterexample"]
    assert RESOURCE_COUNT not in session.facts
    assert second["decision"]["matched_esi_levels"] == []
    # Kept apart for offline checks of the estimator, and decided nothing.
    assert (session.resource_count_hypothesis, session.resource_count_hypothesis_used) == (1, False)


def test_p0_04_the_sbar_does_not_list_a_clinician_only_value_as_reported(corpus) -> None:
    # A session persisted before the fix may already carry the estimate.
    session = Session(concepts={"concept:arm_pain"}, concept_order=["concept:arm_pain"])
    session.facts[RESOURCE_COUNT] = 1

    sbar = build_simple_agent_sbar(
        corpus=corpus, session=session, initial_message="tôi bị đau tay",
        final_message="Hồ sơ đã được chuyển cho nhân viên y tế.", matched_esi_levels=[],
    )

    assert corpus.fact_by_id[RESOURCE_COUNT]["name"] not in sbar["background"]


def test_p0_04_a_clinician_only_value_left_in_facts_proves_nothing(corpus) -> None:
    # Residue of a session saved before the fix: the estimate sits in facts.
    session = Session(concepts={"concept:arm_pain"}, concept_order=["concept:arm_pain"])
    session.facts[RESOURCE_COUNT] = 1

    supported, _missing, _excluded = evaluate_atoms(
        [corpus.atom_by_id["atom:esi_4_one_resource"]], decision_facts(session, corpus)
    )

    assert supported == []
    assert session.facts == {RESOURCE_COUNT: 1}  # stored as it was, never rewritten


def test_p0_04_the_simulation_policy_lets_the_estimate_decide_and_labels_it(corpus) -> None:
    agent = _stopped_and_confirmed_agent(corpus, resource_estimate=1, allow_resource_estimate_for_esi=True)

    agent.process_turn("counterexample", "thôi, tôi không muốn trả lời nữa")
    second = agent.process_turn("counterexample", "đúng rồi, bạn đánh giá đi")

    session = agent.sessions["counterexample"]
    assert second["decision"]["matched_esi_levels"] == [4]
    assert RESOURCE_COUNT not in session.facts and session.resource_count_hypothesis_used is True
    # The patient's card reads "bạn báo cáo" before each value: never the estimate.
    patient_lines = [r for atom in second["decision"]["matched_atoms"] for r in atom["satisfied_requirements"]]
    assert all(line["origin"] != MODEL_ESTIMATE for line in patient_lines)
    # The nurse's handoff shows it, as the model's estimate.
    sbar = build_simple_agent_sbar(
        corpus=corpus, session=session, initial_message="tôi bị đau tay",
        final_message=second["message"], matched_esi_levels=[4],
    )
    staff_lines = [r for citation in sbar["citations"] for r in citation["satisfied_requirements"]]
    assert {(line["fact_target_id"], line["origin"]) for line in staff_lines} == {(RESOURCE_COUNT, MODEL_ESTIMATE)}
    assert "do AI ước lượng" in sbar["background"]


def test_p0_04_a_failed_estimate_is_no_estimate_not_a_failed_turn(corpus) -> None:
    agent = _stopped_and_confirmed_agent(corpus, resource_estimate=None)

    def unavailable(*_args):
        raise TimeoutError("provider timed out")

    agent._resource_estimator = unavailable
    agent.process_turn("counterexample", "thôi, tôi không muốn trả lời nữa")
    second = agent.process_turn("counterexample", "đúng rồi, bạn đánh giá đi")

    session = agent.sessions["counterexample"]
    assert second["decision"]["action"] == "RETURN_INCOMPLETE"
    assert session.resource_count_estimated is True and session.resource_count_hypothesis is None


# -- P0-06: one proposed level, proven criteria only --------------------------


def _levels_named(text: str) -> set[str]:
    # Stand-alone digits 1-5 only: "SpO2", "26", "92" or "37,5" are not ESI levels.
    return set(re.findall(r"(?<!\w)(?<!\d[.,])[1-5](?!\w)(?![.,]\d)", text))


@open_finding("P0-06")
def test_p0_06_the_assessment_names_exactly_one_level(corpus) -> None:
    session = Session(
        concepts={"concept:shortness_of_breath"},
        concept_order=["concept:shortness_of_breath"],
        facts={"fact_target:respiratory_rate": 26, "fact_target:spo2": 92, RESOURCE_COUNT: 1},
        seen_atom_ids=[TACHYPNEA_LOW_SPO2, "atom:esi_4_one_resource"],
    )

    sbar = build_simple_agent_sbar(
        corpus=corpus, session=session, initial_message="tôi khó thở",
        final_message="Hồ sơ đã được chuyển cho nhân viên y tế.", matched_esi_levels=[2, 4],
    )

    assert _levels_named(sbar["assessment"]) == {"2"}
    assert {citation["atom_id"] for citation in sbar["citations"]} == {TACHYPNEA_LOW_SPO2}


@open_finding("P0-06")
def test_p0_06_a_case_without_a_proposal_cites_no_criterion(corpus) -> None:
    session = Session(
        concepts={"concept:shortness_of_breath"},
        concept_order=["concept:shortness_of_breath"],
        facts={"fact_target:respiratory_rate": 18},  # contradicts the tachypnea branch
        seen_atom_ids=[TACHYPNEA_LOW_SPO2, "atom:esi_4_one_resource"],
    )

    sbar = build_simple_agent_sbar(
        corpus=corpus, session=session, initial_message="tôi khó thở",
        final_message="Hồ sơ đã được chuyển cho nhân viên y tế.", matched_esi_levels=[],
    )

    assert sbar["citations"] == []


# -- P0-03: what the model may still do, and the system writer ----------------


def test_p0_03_a_searched_field_can_be_written_and_the_refusal_names_its_code(corpus) -> None:
    toolbox = _toolbox(corpus)

    refused = toolbox.dispatch("record_fact", {"fact_target_id": HEART_RATE, "value": 92})
    toolbox.dispatch("search_fact_targets_for_concepts", {"concept_ids": ["concept:chest_pain"]})
    accepted = toolbox.dispatch("record_fact", {"fact_target_id": HEART_RATE, "value": 92})

    assert refused["code"] == "NOT_GRANTED"
    assert accepted["ok"] is True and toolbox.session.facts[HEART_RATE] == 92


def test_p0_03_a_second_finish_turn_does_not_replace_the_first(corpus) -> None:
    toolbox = _toolbox(corpus)

    toolbox.dispatch("finish_turn", {"intent": "NON_CLINICAL", "conversational_response": "Chào bạn"})
    second = toolbox.dispatch("finish_turn", {"intent": "TRIAGE"})

    assert second["code"] == "TURN_FINISHED"
    assert toolbox.outcome["intent"] == "NON_CLINICAL"


def test_p0_03_the_system_writer_is_audited_and_still_cannot_write_clinician_only_fields(corpus) -> None:
    toolbox = _toolbox(corpus)
    toolbox.dispatch("finish_turn", {"intent": "TRIAGE"})

    recovered = toolbox.system_record_fact(HEART_RATE, 92, source="recover_dropped_measurement")
    refused = toolbox.system_record_fact(RESOURCE_COUNT, 1, source="preask_check")

    assert recovered["ok"] is True and toolbox.session.facts[HEART_RATE] == 92
    assert refused["code"] == "CLINICIAN_ONLY" and RESOURCE_COUNT not in toolbox.session.facts
    audit = [(entry["actor"], entry.get("source")) for entry in toolbox.session.turn_tool_log[1:]]
    assert audit == [("system", "recover_dropped_measurement"), ("system", "preask_check")]
