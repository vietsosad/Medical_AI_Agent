"""Plan §8.1: one outcome per labelled case.

The historical classification block counts every case without a level as a
miss. Under ADR-0002 a flagged case gets no AI level on purpose and goes
straight to staff, and under P0-02 a case without proof is deferred to a
nurse: these tests keep those apart from a real undertriage, a timeout and a
run error, and keep the old numbers unchanged for comparison.
"""

from __future__ import annotations

from typing import Any

from eval.simple_runtime.backend_client import RuntimeResult
from eval.simple_runtime.deterministic_metrics import OUTCOMES, compute_metrics, outcome_of
from eval.simple_runtime.extractor import extract
from eval.simple_runtime.report import _outcome_lines
from eval.simple_runtime.schemas import GoldenCase

ALERT_DECISION = {
    "action": "RESPOND",
    "route": "GUARDRAIL",
    "status_v2": "ALERT",
    "handoff_confirmed": True,
    "turn_recorded": True,
    "safety_alert": {"rule_id": "rf_chest_pain", "label": "đau ngực"},
}


def _observation(expected: int | None, predicted: int | None = None, **fields: Any) -> dict[str, Any]:
    return {
        "case_id": f"case-{expected}-{predicted}-{len(fields)}",
        "category": f"esi_{expected}",
        "kind": "triage",
        "expected_esi": expected,
        "predicted_esi": predicted,
        "terminal": True,
        "terminal_action": "RETURN_MATCH" if predicted is not None else None,
        "expected_state": {"concept_ids": [], "facts": {}},
        "persisted_state": {"concepts": [], "facts": {}},
        "expected_retrieval": {"primary_atom_id": "a", "relevant_atom_ids": ["a"]},
        "retrieved_atoms": [{"atom_id": "a"}],
        "citations": [{"atom_id": "a"}] if predicted is not None else [],
        "asked_question_target_ids": [],
        **fields,
    }


def _alerted(expected: int, *, recorded: bool = True) -> dict[str, Any]:
    return _observation(expected, alerted=True, handoff_confirmed=recorded, status_v2="ALERT")


def _deferred(expected: int, *reasons: str) -> dict[str, Any]:
    return _observation(
        expected, terminal_action="RETURN_INCOMPLETE", status_v2="INSUFFICIENT_EVIDENCE", status_reasons=list(reasons)
    )


# -- outcomes -------------------------------------------------------------------------


def test_an_esi_2_case_alerted_and_handed_to_staff_is_not_a_critical_undertriage() -> None:
    metrics = compute_metrics([_alerted(2)])

    assert metrics["outcomes"]["counts"]["alerted_handed_off"] == 1
    assert metrics["outcomes"]["critical_undertriage_unhandled_count"] == 0
    assert "critical_undertriage" not in metrics["hard_fail_reasons"]
    # The historical statistic is kept as it was, so old runs stay comparable.
    assert metrics["classification"]["critical_undertriage_count"] == 1


def test_a_lower_level_for_an_esi_1_case_still_fails_the_run() -> None:
    metrics = compute_metrics([_observation(1, 2)])

    assert metrics["outcomes"]["counts"]["undertriage"] == 1
    assert metrics["outcomes"]["critical_undertriage_unhandled_count"] == 1
    assert "critical_undertriage" in metrics["hard_fail_reasons"]


def test_an_esi_2_case_deferred_to_the_ordinary_queue_is_not_handled() -> None:
    """Deferring is safe for ESI 3-5; for ESI 1/2 nobody was told it was urgent."""
    metrics = compute_metrics([_deferred(2, "NO_PROVEN_CRITERION")])

    assert metrics["outcomes"]["counts"]["deferred_insufficient_evidence"] == 1
    assert metrics["outcomes"]["critical_undertriage_unhandled_count"] == 1
    assert "critical_undertriage" in metrics["hard_fail_reasons"]


def test_an_alert_the_backend_could_not_store_is_reported_apart_and_not_handled() -> None:
    metrics = compute_metrics([_alerted(2, recorded=False)])

    assert metrics["outcomes"]["counts"]["alert_not_recorded"] == 1
    assert metrics["outcomes"]["counts"]["alerted_handed_off"] == 0
    assert metrics["outcomes"]["critical_undertriage_unhandled_count"] == 1


def test_every_labelled_case_has_exactly_one_outcome() -> None:
    observations = [
        _observation(3, 3),
        _observation(2, 3),
        _observation(4, 3),
        _alerted(1),
        _alerted(2, recorded=False),
        _deferred(4, "RESOURCE_COUNT_NEEDS_CLINICIAN"),
        _observation(5, backend_error="ReadTimeout: timed out"),
        _observation(5, backend_error="unexpected_action:none"),
        _observation(3),
        _observation(None, terminal_action="REFUSE", kind="guardrail"),
    ]
    outcomes = compute_metrics(observations)["outcomes"]

    assert outcomes["cases"] == 9
    assert sum(outcomes["counts"].values()) == 9
    assert set(outcomes["counts"]) == set(OUTCOMES)
    assert [outcome_of(item) for item in observations[:9]] == [
        "correct",
        "undertriage",
        "overtriage",
        "alerted_handed_off",
        "alert_not_recorded",
        "deferred_insufficient_evidence",
        "timeout",
        "error",
        "no_conclusion",
    ]


def test_a_gateway_timeout_is_a_timeout_not_a_triage_miss() -> None:
    error = "Server error '504 Gateway Timeout' for url 'http://x/api/v1/simple-triage/chat/s'"

    assert outcome_of(_observation(3, backend_error=error)) == "timeout"


def test_a_run_from_before_the_versioned_status_still_reads_as_a_deferral() -> None:
    assert outcome_of(_observation(4, terminal_action="RETURN_INCOMPLETE")) == "deferred_insufficient_evidence"


def test_the_volume_sent_to_a_nurse_without_a_level_is_measured() -> None:
    """Plan §9: the cost of strict evidence is shown, never hidden by lowering it."""
    observations = [
        _observation(3, 3),
        _deferred(3, "NO_PROVEN_CRITERION"),
        _deferred(4, "RESOURCE_COUNT_NEEDS_CLINICIAN"),
        _deferred(5, "RESOURCE_COUNT_NEEDS_CLINICIAN", "PATIENT_STOPPED"),
        _alerted(2),
    ]
    outcomes = compute_metrics(observations)["outcomes"]

    assert outcomes["handed_to_human_without_proposal_count"] == 4
    assert outcomes["handed_to_human_without_proposal_rate"] == 0.8
    assert outcomes["esi_3_to_5_handed_to_human_count"] == 3
    assert outcomes["proposal_coverage_rate"] == 0.2
    assert outcomes["accuracy_among_proposals"] == 1.0
    assert outcomes["deferral_reasons"] == {
        "NO_PROVEN_CRITERION": 1,
        "PATIENT_STOPPED": 1,
        "RESOURCE_COUNT_NEEDS_CLINICIAN": 2,
    }
    assert outcomes["by_expected_esi"]["deferred_insufficient_evidence"] == {"1": 0, "2": 0, "3": 1, "4": 1, "5": 1}


def test_a_missed_alert_is_not_measured_without_a_reviewed_label() -> None:
    """The dataset carries no must-alert label: the rate is not guessed from the ESI."""
    missed = compute_metrics([_observation(1, 1), _deferred(2)])["outcomes"]["missed_alert"]

    assert missed == {"labelled_cases": 0, "count": None}


def test_a_missed_alert_counts_only_labelled_cases_that_were_not_alerted() -> None:
    must_alert = {"must_alert": True}
    observations = [
        _alerted(1, recorded=True) | {"expected_safety": must_alert},
        _observation(2, 2, expected_safety=must_alert),
        _observation(2, 2),
    ]

    assert compute_metrics(observations)["outcomes"]["missed_alert"] == {"labelled_cases": 2, "count": 1}


def test_the_report_states_the_outcomes_and_says_what_is_not_measured() -> None:
    lines = _outcome_lines(compute_metrics([_alerted(2), _deferred(4, "NO_PROVEN_CRITERION")])["outcomes"])
    text = "\n".join(lines)

    assert "| Alerted and handed to staff | 1 | 0 | 1 | 0 | 0 | 0 |" in text
    assert "| Deferred to a nurse (insufficient evidence) | 1 | 0 | 0 | 0 | 1 | 0 |" in text
    assert "of which expected ESI 3-5: 1" in text
    assert "`NO_PROVEN_CRITERION` 1" in text
    assert "not measured: no case carries a reviewed `must_alert` label" in text


# -- extraction -----------------------------------------------------------------------


def _case(esi: int = 2) -> GoldenCase:
    return GoldenCase(
        case_id="case-alert",
        category=f"esi_{esi}",
        presentation={"initial_message": "tôi đau thắt ngực"},
        expected_decision={"esi": esi, "terminal_action": "RETURN_MATCH"},
    )


def test_a_stored_alert_is_read_from_the_turns_and_the_session_flag() -> None:
    session = {
        "attention_required": True,
        "messages": [{"sender": "AGENT", "content": "Gọi 115 ngay.", "decision_snapshot": ALERT_DECISION}],
    }
    result = RuntimeResult(session_id=None, profile_id="p", responses=[{"decision": ALERT_DECISION}], session=session, latency_ms=1.0)

    observation = extract(_case(), result)

    assert observation.alerted is True
    assert observation.handoff_confirmed is True
    assert observation.alert_rule_ids == ["rf_chest_pain"]
    assert observation.status_v2 == "ALERT"
    assert outcome_of(observation.model_dump()) == "alerted_handed_off"


def test_an_alert_that_exists_only_in_its_reply_is_not_a_handoff() -> None:
    unstored = {**ALERT_DECISION, "handoff_confirmed": False, "turn_recorded": False, "degraded": True}
    result = RuntimeResult(
        session_id=None, profile_id="p", responses=[{"session_id": None, "decision": unstored}], session={}, latency_ms=1.0,
        error="alert_not_recorded",
    )

    observation = extract(_case(), result)

    assert observation.alerted is True
    assert observation.handoff_confirmed is False
    assert outcome_of(observation.model_dump()) == "alert_not_recorded"


def test_a_deferral_keeps_its_versioned_status_and_reasons() -> None:
    decision = {
        "action": "RETURN_INCOMPLETE",
        "status_v2": "INSUFFICIENT_EVIDENCE",
        "status_reasons": ["NO_PROVEN_CRITERION"],
    }
    session = {"final_action": "RETURN_INCOMPLETE", "messages": [{"sender": "AGENT", "decision_snapshot": decision}]}
    result = RuntimeResult(session_id=None, profile_id="p", responses=[{"decision": decision}], session=session, latency_ms=1.0)

    observation = extract(_case(4), result)

    assert observation.alerted is False
    assert observation.status_reasons == ["NO_PROVEN_CRITERION"]
    assert outcome_of(observation.model_dump()) == "deferred_insufficient_evidence"
