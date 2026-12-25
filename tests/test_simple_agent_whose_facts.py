"""What a message says about a relative is not written into the patient's own case."""

from __future__ import annotations

import numpy as np
import pytest

from src.simple_agent.corpus import Corpus
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import AgentToolbox

CHEST_PAIN = "concept:chest_pain"


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _toolbox(corpus: Corpus, message: str) -> AgentToolbox:
    session = Session()
    session.remember_turn("patient", message)
    return AgentToolbox(corpus, session, lambda _text: np.zeros(1536, dtype=np.float32))


def _record(toolbox: AgentToolbox, concept_id: str, label: str | None = None) -> None:
    toolbox.seen_concept_ids.add(concept_id)
    person = {"subject": "OTHER_PERSON", "subject_label": label} if label else {}
    assert toolbox.dispatch("record_concept", {"concept_id": concept_id, **person})["ok"]


def test_facts_written_before_the_person_is_named_follow_the_person(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "Bố tôi 71 tuổi, đau ngực, không sốt, huyết áp hơi cao")
    session = toolbox.session
    toolbox.system_record_fact("fact_target:fever_present", "NO", source="test")
    toolbox.surfaced_fact_ids.add("fact_target:systolic_bp")
    toolbox.dispatch(
        "record_qualitative_observation", {"fact_target_id": "fact_target:systolic_bp", "observation": "hơi cao"}
    )

    _record(toolbox, CHEST_PAIN, "bố của bạn")

    assert session.facts == {"fact_target:fever_present": "NO"}
    assert session.qualitative_observations == {"fact_target:systolic_bp": "hơi cao"}
    assert session.needs_precision == {"fact_target:systolic_bp"}
    session.switch_subject("SELF")
    assert not (session.facts or session.qualitative_observations or session.needs_precision)


def test_a_patient_with_a_complaint_keeps_their_own_facts(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus, "Tôi đau ngực, không sốt. Bố tôi cũng đau ngực")
    _record(toolbox, CHEST_PAIN)
    toolbox.system_record_fact("fact_target:fever_present", "NO", source="test")

    _record(toolbox, CHEST_PAIN, "bố của bạn")

    assert toolbox.session.facts == {}
    toolbox.session.switch_subject("SELF")
    assert toolbox.session.facts == {"fact_target:fever_present": "NO"}
