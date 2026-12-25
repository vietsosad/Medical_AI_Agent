"""Silence is not a "no": what the patient did not deny stays open."""

from __future__ import annotations

import unicodedata

import numpy as np
import pytest

from src.simple_agent.corpus import Corpus
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import REFUSED_NOT_STATED, AgentToolbox

FEVER = "fact_target:fever_present"


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _toolbox(corpus: Corpus, message: str) -> AgentToolbox:
    session = Session()
    session.remember_turn("patient", message)
    return AgentToolbox(corpus, session, lambda _text: np.zeros(1536, dtype=np.float32))


def test_a_no_the_patient_did_not_say_is_refused(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "tôi thấy khó chịu trong người")

    for value in ("NO", "UNKNOWN"):
        assert toolbox.dispatch("record_fact", {"fact_target_id": FEVER, "value": value})["code"] == REFUSED_NOT_STATED
    batch = toolbox.dispatch("record_facts", {"items": [{"fact_target_id": FEVER, "value": "NO"}]})

    assert batch["results"][0]["code"] == REFUSED_NOT_STATED
    assert FEVER not in toolbox.session.facts


@pytest.mark.parametrize("message", ["mình thấy không khoẻ", "trong người ko được khỏe", "tự nhiên thấy không ổn"])
def test_not_well_denies_nothing(corpus: Corpus, message: str) -> None:
    refused = _toolbox(corpus, message).dispatch("record_fact", {"fact_target_id": FEVER, "value": "NO"})

    assert refused["code"] == REFUSED_NOT_STATED
    denied = _toolbox(corpus, f"{message} nhưng không sốt")
    assert denied.dispatch("record_fact", {"fact_target_id": FEVER, "value": "NO"})["ok"]


@pytest.mark.parametrize("message", ["mệt mà không sốt", "ko sốt", "em hông có sốt", "hết sốt rồi", "người vẫn mát", "chưa đo nữa"])
def test_a_no_the_patient_may_have_said_is_recorded(corpus: Corpus, message: str) -> None:
    toolbox = _toolbox(corpus, message)

    assert toolbox.dispatch("record_fact", {"fact_target_id": FEVER, "value": "NO"})["ok"]


def test_a_no_typed_with_separate_accents_is_heard(corpus: Corpus) -> None:
    typed = unicodedata.normalize("NFD", "mệt mà không sốt")
    assert typed != "mệt mà không sốt"

    assert _toolbox(corpus, typed).dispatch("record_fact", {"fact_target_id": FEVER, "value": "NO"})["ok"]


def test_the_pending_question_may_be_denied_in_any_words(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "người mát lắm")
    toolbox.session.last_question = FEVER

    assert toolbox.dispatch("record_fact", {"fact_target_id": FEVER, "value": "NO"})["ok"]


def test_a_yes_needs_no_such_word(corpus: Corpus) -> None:
    assert _toolbox(corpus, "người nóng ran").dispatch("record_fact", {"fact_target_id": FEVER, "value": "YES"})["ok"]
