"""The alert handoff (plan §7.2, Mẫu A): a flagged case with no proven proposal.

Offline: the SQL corpus bundle and hand-built sessions -- no network, no LLM.
"""

from __future__ import annotations

import re
from datetime import datetime

import pytest

from src.simple_agent.sbar import (
    ALERT_HANDOFF,
    INTAKE,
    PROPOSAL,
    CaseAlert,
    build_simple_agent_sbar,
)
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

RESPIRATORY_RATE = "fact_target:respiratory_rate"
SPO2 = "fact_target:spo2"
TACHYPNEA_LOW_SPO2 = "atom:esi_2_danger_zone_tachypnea_low_spo2"
# 08:10 UTC is 15:10 in Vietnam, the time a handoff states.
RAISED = datetime(2026, 12, 17, 8, 10)
SEEN = datetime(2026, 12, 17, 8, 12)


@pytest.fixture(scope="module")
def corpus():
    return load_corpus_from_sql_bundle()


def _breathless(**overrides: object) -> Session:
    values: dict[str, object] = {
        "concepts": {"concept:shortness_of_breath"},
        "concept_order": ["concept:shortness_of_breath"],
        "subject_type": "OTHER_PERSON",
        "subject_label": "mẹ của bạn",
    }
    values.update(overrides)
    return Session(**values)  # type: ignore[arg-type]


def _levels_named(text: str) -> set[str]:
    return set(re.findall(r"ESI\s*(\d)", text))


def test_a_flagged_case_without_a_proposal_hands_off_the_alert(corpus) -> None:
    alert = CaseAlert(label="khó thở dữ dội", raised_at=RAISED)

    sbar = build_simple_agent_sbar(corpus=corpus, session=_breathless(), matched_esi_levels=[], alert=alert)

    assert (sbar["kind"], sbar["proposed_esi"], sbar["citations"]) == (ALERT_HANDOFF, None, [])
    situation = sbar["situation"]
    assert "mẹ của người dùng (người dùng khai hộ)" in situation
    assert "Đã phát cảnh báo khẩn lúc 15 giờ 10 ngày 17/12/2026" in situation
    assert "“khó thở dữ dội”" in situation and "chưa có xác nhận tiếp nhận" in situation
    # A: the alert is not a level, and no level is set.
    assert "Chưa xác lập mức ESI" in sbar["assessment"]
    assert _levels_named(sbar["assessment"] + sbar["recommendation"]) == set()
    # R: one action for the nurse on duty, how to confirm receipt, no time promise.
    recommendation = sbar["recommendation"]
    assert recommendation.startswith(
        "Đề nghị điều dưỡng trực xác nhận đã nhận cảnh báo ngay và đánh giá theo quy trình khẩn của cơ sở."
    )
    assert "Ghi lại thời điểm liên hệ và kết quả tiếp nhận." in recommendation
    assert not re.search(r"\d+\s*phút", recommendation)
    assert sbar["open_alert"] == {"label": "khó thở dữ dội", "raised_at": f"{RAISED.isoformat()}Z", "seen_at": None}


def test_an_alert_someone_has_seen_is_stated_as_seen(corpus) -> None:
    alert = CaseAlert(label="khó thở dữ dội", raised_at=RAISED, seen_at=SEEN)

    sbar = build_simple_agent_sbar(corpus=corpus, session=_breathless(), matched_esi_levels=[], alert=alert)

    assert "nhân viên y tế đã xác nhận thấy cảnh báo lúc 15 giờ 12 ngày 17/12/2026" in sbar["situation"]
    assert "chưa có xác nhận" not in sbar["situation"]
    assert sbar["recommendation"].startswith("Đề nghị điều dưỡng phụ trách đánh giá ngay")


def test_a_proven_proposal_stays_a_proposal_and_names_the_open_alert(corpus) -> None:
    session = _breathless(facts={RESPIRATORY_RATE: 26, SPO2: 92}, seen_atom_ids=[TACHYPNEA_LOW_SPO2])
    alert = CaseAlert(label="khó thở dữ dội", raised_at=RAISED)

    sbar = build_simple_agent_sbar(corpus=corpus, session=session, matched_esi_levels=[2], alert=alert)

    assert (sbar["kind"], sbar["proposed_esi"]) == (PROPOSAL, 2)
    assert "Đã phát cảnh báo khẩn" in sbar["situation"]


def test_the_alert_outranks_a_stored_level_nothing_proves(corpus) -> None:
    alert = CaseAlert(label="ngất hoặc bất tỉnh", raised_at=RAISED)

    sbar = build_simple_agent_sbar(corpus=corpus, session=_breathless(), matched_esi_levels=[4], alert=alert)

    assert (sbar["kind"], sbar["proposed_esi"], sbar["citations"]) == (ALERT_HANDOFF, None, [])
    assert _levels_named(sbar["assessment"]) == set()


def test_an_unflagged_case_keeps_its_intake_note(corpus) -> None:
    sbar = build_simple_agent_sbar(corpus=corpus, session=_breathless(), matched_esi_levels=[])

    assert (sbar["kind"], sbar["open_alert"]) == (INTAKE, None)
    assert "cảnh báo" not in sbar["situation"]
