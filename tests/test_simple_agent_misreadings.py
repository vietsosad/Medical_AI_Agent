"""A bruise is not bluish skin: findings that only share a word with what was said."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from src.simple_agent.corpus import Corpus
from src.simple_agent.misreadings import misreading
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import REFUSED_NOT_STATED, AgentToolbox

CYANOSIS = "fact_target:cyanosis_present"
BURN = "fact_target:burn_location"
PREGNANCY = "fact_target:pregnancy_status"
STIFF_NECK = "fact_target:neck_stiffness_present"
CASES = Path(__file__).parents[1] / "eval" / "generated_mock_v2"


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _toolbox(corpus: Corpus, *messages: str) -> AgentToolbox:
    session = Session()
    for message in messages:
        session.remember_turn("patient", message)
    toolbox = AgentToolbox(corpus, session, lambda _text: np.zeros(1536, dtype=np.float32))
    toolbox.surfaced_fact_ids.add(CYANOSIS)  # a search offered it, as it does for "tím"
    return toolbox


@pytest.mark.parametrize(
    ("item_id", "value", "said"),
    [
        (CYANOSIS, "YES", "Giờ da bìu chuyển tím đen cả mảng, hơi sưng. Chắc chỉ bầm thôi."),
        (CYANOSIS, "YES", "ngã xe, mặt bầm tím"),
        (CYANOSIS, "YES", "người xanh xao, tay chân nổi nhiều vết bầm tím"),
        (BURN, "FACE_OR_NECK", "cổ có vệt đỏ dài, nổi bóng nước nhỏ, rát như bị bỏng, chắc do kiến ba khoang"),
        ("concept:recent_burn", None, "đi tiểu rát như phỏng"),
        (PREGNANCY, "POSTPARTUM", "Con gái e mới sinh đc 6 ngày, 2 hôm nay da bé vàng"),
        ("concept:postpartum_state", None, "bé nhà em vừa sinh được 3 tuần, bú ít hẳn"),
        (STIFF_NECK, "YES", "bị xe tông vô đuôi, tối qua mỏi cổ, sáng nay đau cổ"),
        (STIFF_NECK, "YES", "sốt với đau cổ họng"),
    ],
)
def test_a_finding_the_words_do_not_state_is_refused(item_id: str, value: str | None, said: str) -> None:
    assert misreading(item_id, value, said)


@pytest.mark.parametrize(
    ("item_id", "value", "said"),
    [
        (CYANOSIS, "YES", "ngã đập ngực, bầm tím cả mảng, giờ môi tím, thở gấp"),
        (CYANOSIS, "YES", "bé bị bầm ở trán, giờ người tím tái"),
        (CYANOSIS, "YES", "ho một tràng là mặt tím đen lại"),
        (CYANOSIS, "YES", "bị đè vào bụng, bầm tím, da xanh tái"),
        (CYANOSIS, "NO", "chỉ bầm tím thôi"),
        (BURN, "MULTIPLE_AREAS", "tắm nắng cả chiều, lưng đỏ rực, rát như bị bỏng"),
        (BURN, "HAND", "đụng tay vào bàn ủi, rát như bị bỏng"),
        (BURN, "HAND", "em bị bỏng tay"),
        (PREGNANCY, "POSTPARTUM", "Em mới sinh được 9 ngày, sốt cao"),
        (PREGNANCY, "POSTPARTUM", "vợ em sinh mổ được 10 ngày, bé vừa sinh được 10 ngày thì khỏe"),
        (PREGNANCY, "PREGNANT", "con em mới sinh được 13 tháng, giờ em có bầu 8 tuần"),
        (STIFF_NECK, "YES", "đau cổ, cổ cứng khó cúi"),
        (STIFF_NECK, "YES", "đau cổ, không quay đầu được"),
    ],
)
def test_a_finding_the_words_do_state_is_kept(item_id: str, value: str | None, said: str) -> None:
    assert misreading(item_id, value, said) is None


def test_a_bruise_no_longer_proves_the_highest_level(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "Trượt chân ngã, giờ da bìu tím đen cả mảng, chắc chỉ bầm thôi")

    by_model = toolbox.dispatch("record_fact", {"fact_target_id": CYANOSIS, "value": "YES"})
    by_precheck = toolbox.system_record_fact(CYANOSIS, "YES", source="preask_check")

    assert by_model["code"] == by_precheck["code"] == REFUSED_NOT_STATED
    assert CYANOSIS not in toolbox.session.facts


def test_what_was_said_in_an_earlier_message_counts(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "em bị ngã, giờ môi tím", "tay em bầm tím nữa")

    assert toolbox.dispatch("record_fact", {"fact_target_id": CYANOSIS, "value": "YES"})["ok"]


def test_the_answer_to_the_pending_question_stands(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "em bị ngã, tay bầm tím", "dạ có")
    toolbox.session.last_question = CYANOSIS

    assert toolbox.dispatch("record_fact", {"fact_target_id": CYANOSIS, "value": "YES"})["ok"]


def test_a_complaint_the_words_do_not_state_is_refused(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "con gái em mới sinh được 6 ngày, da bé vàng")
    toolbox.seen_concept_ids = {"concept:postpartum_state", "concept:jaundice"}
    about_the_baby = {"subject": "OTHER_PERSON", "subject_label": "con"}

    refused = toolbox.dispatch("record_concept", {"concept_id": "concept:postpartum_state", **about_the_baby})
    kept = toolbox.dispatch("record_concept", {"concept_id": "concept:jaundice", **about_the_baby})

    assert refused["code"] == REFUSED_NOT_STATED
    assert kept["ok"]
    assert toolbox.session.concept_order == ["concept:jaundice"]


def test_no_labelled_finding_is_refused() -> None:
    """Every fact and concept labelled in the synthetic cases, against the opening it was labelled from."""
    checked = 0
    for split in ("train", "validation", "test", "needs_medical_review"):
        for line in (CASES / f"{split}.jsonl").read_text("utf-8").splitlines():
            case = json.loads(line)
            state, opening = case["expected_state"], case["presentation"]["initial_message"]
            for item_id, value in [*state["facts"].items(), *((concept, None) for concept in state["concept_ids"])]:
                assert misreading(item_id, value, opening) is None, (case["case_id"], item_id)
                checked += 1
    assert checked > 7000
