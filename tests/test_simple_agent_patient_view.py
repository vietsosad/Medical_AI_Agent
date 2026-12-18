"""The patient's view of a turn (plan §7.1, G3): an allowlist over the audit snapshot."""

from __future__ import annotations

import copy

import numpy as np

from src.api.routes_simple_triage import _fixed_reply
from src.simple_agent.agent import SimpleTriageAgent
from src.simple_agent.emergency_screen import screen_patient_message
from src.simple_agent.patient_view import (
    AUDIT_ONLY_FIELDS,
    PATIENT_DECISION_FIELDS,
    patient_decision,
    patient_reply,
)
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import AgentToolbox


def _embed(_: str) -> np.ndarray:
    return np.zeros(1536, dtype=np.float32)


def _real_turn() -> dict:
    def understanding(toolbox: AgentToolbox, message: str) -> None:
        toolbox.search_clinical_concepts(message)
        toolbox.record_concept(concept_id="concept:chest_pain", subject="SELF", status="ASSERTED")
        toolbox.finish_turn(intent="TRIAGE")

    agent = SimpleTriageAgent(
        corpus=load_corpus_from_sql_bundle(), embedder=_embed, understanding_fn=understanding,
        phraser=lambda kind, ctx: kind,
    )
    return agent.process_turn("patient-view", "tôi bị đau ngực")


def test_the_two_lists_do_not_overlap() -> None:
    assert not PATIENT_DECISION_FIELDS & AUDIT_ONLY_FIELDS


def test_every_field_of_an_agent_turn_is_classified() -> None:
    """A new decision field fails here until someone decides whether a patient may read it."""
    decision = _real_turn()["decision"]

    assert set(decision) - PATIENT_DECISION_FIELDS - AUDIT_ONLY_FIELDS == set()
    assert {"tool_calls", "retrieval_query", "retrieved_atoms_this_turn", "reason"} <= set(decision)


def test_every_field_of_an_alert_reply_is_classified() -> None:
    signal = screen_patient_message("con tôi ngất xỉu")
    assert signal is not None
    reply = _fixed_reply(
        Session(), "Gọi 115.", reason="EMERGENCY_SCREEN_ALERT", signal=signal,
        handoff_confirmed=True, turn_recorded=True,
    )

    assert set(reply["decision"]) - PATIENT_DECISION_FIELDS - AUDIT_ONLY_FIELDS == set()
    shown = patient_decision(reply["decision"])
    assert (shown["status_v2"], shown["safety_alert"]["rule_id"]) == ("ALERT", signal.rule_id)
    assert "reason" not in shown


def test_the_patient_view_drops_the_trace_and_keeps_what_the_ui_draws() -> None:
    turn = _real_turn()
    turn["decision"]["corpus_release"] = {"release_id": "r1", "checksum": "c1"}

    shown = patient_decision(turn["decision"])

    assert not set(shown) & AUDIT_ONLY_FIELDS
    assert shown["action"] == turn["decision"]["action"]
    assert shown["question_target_id"] == turn["decision"]["question_target_id"]
    assert shown["question_input"] == turn["decision"]["question_input"]
    assert shown["recorded_symptoms"] == turn["decision"]["recorded_symptoms"]


def test_the_stored_snapshot_is_left_whole() -> None:
    """The route stores the same dict it returns: the view must be a copy."""
    turn = _real_turn()
    reply = {"session_id": "s-1", **turn}
    before = copy.deepcopy(reply)

    shown = patient_reply(reply)

    assert reply == before
    assert shown["session_id"] == "s-1" and shown["message"] == turn["message"]
    assert "tool_calls" not in shown["decision"] and "tool_calls" in reply["decision"]


def test_a_turn_without_a_decision_shows_nothing() -> None:
    assert patient_decision(None) == {}
    assert patient_decision({}) == {}
    assert patient_reply({"session_id": None, "message": "x"}) == {"session_id": None, "message": "x"}
