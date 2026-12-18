"""A case's conclusion, verified once and read back as it was (plan P0-07, T16)."""

from __future__ import annotations

import copy
from datetime import datetime

import pytest

from src.models.db_models import SimpleAgentChatSession, SimpleAgentDecisionRecord
from src.services.simple_decision_record import (
    FROM_RECORD,
    IN_PROGRESS,
    NO_PROPOSAL,
    NO_RECORD,
    PROPOSAL_WITHHELD,
    VERIFIED,
    conclude,
    content_sha256,
    render_handoff,
)
from src.simple_agent.fingerprint import DECISION_POLICY_VERSION
from src.simple_agent.sbar import CaseAlert, build_simple_agent_sbar, conclusion_sbar, with_alert
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

TACHYPNEA_LOW_SPO2 = "atom:esi_2_danger_zone_tachypnea_low_spo2"
RAISED = datetime(2026, 12, 18, 1, 30)
ALERT = CaseAlert(label="khó thở dữ dội", raised_at=RAISED)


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


def _result(action: str, levels: list[int], status: str, reasons: list[str] | None = None) -> dict:
    return {
        "message": "Hồ sơ đã được chuyển cho điều dưỡng.",
        "decision": {
            "route": "TRIAGE",
            "action": action,
            "matched_esi_levels": levels,
            "matched_atoms": [{"atom_id": "x"}] if levels else [],
            "status_v2": status,
            "status_reasons": reasons or [],
        },
    }


def _row(conclusion, *, version: int = 1) -> SimpleAgentDecisionRecord:
    proof = conclusion.proof.model_dump(mode="json")
    return SimpleAgentDecisionRecord(
        session_id="case-1",
        version=version,
        recorded_at=datetime(2026, 12, 18, 1, 0),
        proof_version=conclusion.proof.proof_version,
        release_id=conclusion.proof.release_id,
        proposed_esi=conclusion.proof.proposed_esi,
        verification_status=conclusion.verification_status,
        verification_problems=list(conclusion.problems),
        proof=proof,
        sbar=copy.deepcopy(conclusion.sbar),
        content_sha256=content_sha256(proof, conclusion.sbar),
    )


def _chat(status: str = "COMPLETED", levels: list[int] | None = None) -> SimpleAgentChatSession:
    return SimpleAgentChatSession(
        session_id="case-1", patient_id="patient-1", status=status, matched_esi_levels=levels or []
    )


# -- conclude -----------------------------------------------------------------------


def test_a_proven_proposal_is_kept_and_recorded_as_verified(corpus) -> None:
    result = _result("RETURN_MATCH", [2], "PROPOSED")

    conclusion = conclude(result=result, engine_session=_breathless(), corpus=corpus, session_id="case-1")

    assert conclusion is not None
    assert (conclusion.verification_status, conclusion.problems, conclusion.withheld_esi) == (VERIFIED, (), None)
    assert (conclusion.sbar["kind"], conclusion.sbar["proposed_esi"]) == ("PROPOSAL", 2)
    assert result["decision"]["matched_esi_levels"] == [2]
    assert conclusion.proof.policy_version == DECISION_POLICY_VERSION


def test_an_unproven_proposal_is_withheld_everywhere_at_once(corpus) -> None:
    result = _result("RETURN_MATCH", [3], "PROPOSED")

    conclusion = conclude(result=result, engine_session=Session(), corpus=corpus, session_id="case-1")

    assert conclusion is not None
    assert (conclusion.verification_status, conclusion.withheld_esi) == (PROPOSAL_WITHHELD, 3)
    assert conclusion.proof.proposed_esi is None and conclusion.proof.evidence == ()
    assert conclusion.proof.reason_codes == ("PROOF_NOT_VERIFIED",)
    decision = result["decision"]
    assert (decision["matched_esi_levels"], decision["matched_atoms"], decision["status_v2"]) == (
        [],
        [],
        "INSUFFICIENT_EVIDENCE",
    )
    assert decision["status_reasons"] == ["PROOF_NOT_VERIFIED"]
    assert (conclusion.sbar["kind"], conclusion.sbar["citations"]) == ("INTAKE", [])


def test_an_ending_without_a_level_is_recorded_with_nothing_to_prove(corpus) -> None:
    result = _result("RETURN_INCOMPLETE", [], "INSUFFICIENT_EVIDENCE", ["NO_PROVEN_CRITERION"])

    conclusion = conclude(result=result, engine_session=Session(), corpus=corpus, session_id="case-1")

    assert conclusion is not None and conclusion.verification_status == NO_PROPOSAL
    assert result["decision"]["status_reasons"] == ["NO_PROVEN_CRITERION"]


def test_a_turn_that_does_not_conclude_records_nothing(corpus) -> None:
    result = _result("ASK_NEXT", [], "NEED_PATIENT_INFO")

    assert conclude(result=result, engine_session=Session(), corpus=corpus, session_id="case-1") is None


# -- the stored handoff and the live alert --------------------------------------------


@pytest.mark.parametrize(
    ("session", "levels"),
    [(_breathless(), [2]), (Session(), []), (_breathless(), [3])],
    ids=["proposal", "intake", "unverified"],
)
@pytest.mark.parametrize("alert", [None, ALERT, CaseAlert(label="ngất", raised_at=RAISED, seen_at=RAISED)])
def test_a_stored_handoff_with_the_alert_reads_as_a_fresh_one(corpus, session, levels, alert) -> None:
    stored = conclusion_sbar(corpus=corpus, session=session, matched_esi_levels=levels)

    assert with_alert(stored, alert) == build_simple_agent_sbar(
        corpus=corpus, session=session, matched_esi_levels=levels, alert=alert
    )


def test_a_concluded_case_reads_its_record_with_the_live_alert(corpus) -> None:
    conclusion = conclude(
        result=_result("RETURN_MATCH", [2], "PROPOSED"), engine_session=_breathless(), corpus=corpus, session_id="case-1"
    )

    handoff = render_handoff(
        chat=_chat(levels=[2]), record=_row(conclusion), engine_session=_breathless(), corpus=corpus, alert=ALERT
    )

    assert (handoff["kind"], handoff["proposed_esi"]) == ("PROPOSAL", 2)
    assert "Đã phát cảnh báo khẩn lúc 08 giờ 30 ngày 18/12/2026" in handoff["situation"]
    record = handoff["record"]
    assert (record["source"], record["version"], record["verification"]) == (FROM_RECORD, 1, VERIFIED)
    assert "căn cứ đã được kiểm chứng" in record["note"] and "08 giờ 00 ngày 18/12/2026" in record["note"]


def test_an_intake_record_with_an_alert_becomes_the_alert_handoff(corpus) -> None:
    conclusion = conclude(
        result=_result("RETURN_INCOMPLETE", [], "INSUFFICIENT_EVIDENCE"),
        engine_session=Session(),
        corpus=corpus,
        session_id="case-1",
    )

    handoff = render_handoff(chat=_chat(), record=_row(conclusion), engine_session=Session(), corpus=corpus, alert=ALERT)

    assert (handoff["kind"], handoff["record"]["source"]) == ("ALERT_HANDOFF", FROM_RECORD)
    assert "AI không đề xuất mức ESI" in handoff["record"]["note"]


def test_a_record_that_fails_its_hash_is_not_trusted(corpus) -> None:
    conclusion = conclude(
        result=_result("RETURN_MATCH", [2], "PROPOSED"), engine_session=_breathless(), corpus=corpus, session_id="case-1"
    )
    row = _row(conclusion)
    row.sbar = {**row.sbar, "proposed_esi": 1}

    handoff = render_handoff(chat=_chat(levels=[2]), record=row, engine_session=_breathless(), corpus=corpus, alert=None)

    assert (handoff["record"]["source"], handoff["kind"], handoff["citations"]) == (NO_RECORD, "UNVERIFIED_PROPOSAL", [])


def test_a_concluded_case_without_a_record_cites_nothing_from_todays_corpus(corpus) -> None:
    """Plan T16: the live build would cite the criterion; a legacy case does not."""
    live = build_simple_agent_sbar(corpus=corpus, session=_breathless(), matched_esi_levels=[2])
    assert live["citations"]

    handoff = render_handoff(chat=_chat(levels=[2]), record=None, engine_session=_breathless(), corpus=corpus, alert=None)

    assert (handoff["kind"], handoff["proposed_esi"], handoff["citations"]) == ("UNVERIFIED_PROPOSAL", None, [])
    assert "ESI 2" in handoff["assessment"] and "chưa được xác minh" in handoff["assessment"]
    assert handoff["record"]["source"] == NO_RECORD and handoff["record"]["note"].startswith("Chưa xác minh")


def test_a_case_in_progress_is_a_provisional_note(corpus) -> None:
    handoff = render_handoff(
        chat=_chat(status="ACTIVE"), record=None, engine_session=Session(), corpus=corpus, alert=ALERT
    )

    assert (handoff["kind"], handoff["record"]["source"]) == ("ALERT_HANDOFF", IN_PROGRESS)
    assert handoff["record"]["note"].startswith("Phiếu tạm")
