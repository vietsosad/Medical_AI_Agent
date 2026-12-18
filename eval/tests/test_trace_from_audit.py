"""The harness reads each case's turns from the stored audit snapshots (plan §8, G3).

The patient API now returns only the patient's view of a turn -- no tool
calls, no retrieval, no reason codes -- so tool-call, retrieval and deferral
measures read the stored snapshots, from the same database the harness
already reads the case state from. A case it cannot find there is marked,
and the snapshot is not publishable as a baseline.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import Session, SQLModel, create_engine

import eval.simple_runtime.extractor as extractor
from eval.simple_runtime.backend_client import RuntimeResult
from eval.simple_runtime.deterministic_metrics import compute_metrics
from eval.simple_runtime.extractor import extract
from eval.simple_runtime.provenance import provenance_issues
from eval.simple_runtime.schemas import GoldenCase
from src.models.db_models import SimpleAgentChatMessage, SimpleAgentSessionRecord
from src.simple_agent.patient_view import patient_decision

SESSION_ID = "case-audit-1"
TOOL_CALLS = [
    {"tool": "search_clinical_concepts", "arguments": {"query": "khó thở"}, "result": {}},
    {"tool": "record_fact", "arguments": {"fact_target_id": "fact_target:spo2"}, "result": {}},
]
ASKING = {
    "route": "TRIAGE",
    "action": "ASK_NEXT",
    "question_target_id": "fact_target:spo2",
    "status_v2": "IN_PROGRESS",
    "reason": "ASKING",
    "tool_calls": TOOL_CALLS,
    "retrieved_atoms_this_turn": [{"atom_id": "atom:a", "score": 0.8, "confident_enough_to_ask": True}],
}
ENDING = {
    "route": "TRIAGE",
    "action": "RETURN_INCOMPLETE",
    "status_v2": "INSUFFICIENT_EVIDENCE",
    "status_reasons": ["NO_PROVEN_CRITERION"],
    "reason": "NOTHING_LEFT_TO_ASK",
    "tool_calls": TOOL_CALLS[:1],
    "retrieved_atoms_this_turn": [{"atom_id": "atom:b", "score": 0.7, "confident_enough_to_ask": False}],
}


@pytest.fixture
def backend_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    engine = create_engine(f"sqlite:///{tmp_path / 'backend.db'}")
    SQLModel.metadata.create_all(
        engine, tables=[SimpleAgentChatMessage.__table__, SimpleAgentSessionRecord.__table__]
    )
    monkeypatch.setattr(extractor, "sync_engine", engine)
    return engine


def _store(engine: Any, *rows: SimpleAgentChatMessage) -> None:
    with Session(engine) as db:
        db.add_all(rows)
        db.commit()


def _agent(turn: int, decision: dict[str, Any], channel: str | None = "TRIAGE") -> SimpleAgentChatMessage:
    return SimpleAgentChatMessage(
        session_id=SESSION_ID, turn_index=turn, sender="AGENT", content="...", channel=channel,
        action=decision.get("action"), decision_snapshot=decision,
    )


def _patient(turn: int) -> SimpleAgentChatMessage:
    return SimpleAgentChatMessage(session_id=SESSION_ID, turn_index=turn, sender="PATIENT", content="khó thở")


def _case() -> GoldenCase:
    return GoldenCase(
        case_id="case-audit",
        category="esi_4",
        presentation={"initial_message": "tôi hơi khó thở"},
        expected_decision={"esi": 4, "terminal_action": "RETURN_MATCH"},
    )


def _patient_api_result(*decisions: dict[str, Any]) -> RuntimeResult:
    """What the patient API now returns for these turns: the patient's view only."""
    shown = [patient_decision(decision) for decision in decisions]
    session = {
        "final_action": decisions[-1]["action"],
        "messages": [{"sender": "AGENT", "content": "...", "decision_snapshot": view} for view in shown],
    }
    return RuntimeResult(
        session_id=SESSION_ID, profile_id="p", responses=[{"decision": view} for view in shown],
        session=session, latency_ms=1.0,
    )


def test_the_stored_turns_are_read_in_order_without_patient_or_care_team_rows(backend_db: Any) -> None:
    _store(
        backend_db,
        _agent(1, ENDING),
        _patient(0),
        _agent(0, ASKING, channel=None),  # rows from before the channel column
        _agent(2, {"action": "RESPOND", "note": "a message from the care team"}, channel="CARE_TEAM"),
    )

    assert extractor._stored_snapshots(SESSION_ID) == [ASKING, ENDING]
    assert extractor._stored_snapshots(None) == []


def test_tool_calls_retrieval_and_reasons_come_from_the_audit(backend_db: Any) -> None:
    _store(backend_db, _patient(0), _agent(0, ASKING), _patient(1), _agent(1, ENDING))

    observation = extract(_case(), _patient_api_result(ASKING, ENDING))

    assert observation.trace_source == "AUDIT"
    assert observation.tool_call_count == 3
    assert [atom["atom_id"] for atom in observation.retrieved_atoms] == ["atom:a", "atom:b"]
    assert observation.status_reasons == ["NO_PROVEN_CRITERION"]
    assert observation.decision_snapshots == [ASKING, ENDING]


def test_a_case_missing_from_the_database_is_marked_and_blocks_a_baseline(backend_db: Any) -> None:
    observation = extract(_case(), _patient_api_result(ASKING, ENDING))

    assert observation.trace_source == "PATIENT_VIEW"
    assert (observation.tool_call_count, observation.retrieved_atoms) == (0, [])
    metrics = compute_metrics([observation.model_dump()])
    assert metrics["trace"] == {"from_audit": 0, "patient_view_only": 1}
    assert any("without their stored trace" in issue for issue in provenance_issues({}, metrics))


def test_an_alert_reply_that_was_not_stored_is_the_last_decision(backend_db: Any) -> None:
    _store(backend_db, _patient(0), _agent(0, ASKING))
    unstored = {
        "action": "RESPOND",
        "route": "GUARDRAIL",
        "status_v2": "ALERT",
        "handoff_confirmed": False,
        "turn_recorded": False,
        "safety_alert": {"rule_id": "rf_syncope", "label": "ngất"},
    }
    result = _patient_api_result(ASKING)
    result.responses.append({"session_id": SESSION_ID, "decision": unstored})

    observation = extract(_case(), result)

    assert observation.status_v2 == "ALERT"
    assert (observation.alerted, observation.handoff_confirmed) == (True, False)
