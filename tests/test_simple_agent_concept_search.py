"""Concept search: three rankings fused by reciprocal rank (corpus.py, tools.py)."""

from __future__ import annotations

import numpy as np
import pytest

from src.simple_agent.corpus import Corpus, reciprocal_rank_fusion
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import EMBEDDING_CANDIDATES, AgentToolbox


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _search(corpus: Corpus, query: str, cosine: dict[str, float], monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Search with the given cosines; every other concept has none in common with the query."""
    rows = [cosine.get(meta["concept_id"], 0.0) for meta in corpus.concept_metadata]
    monkeypatch.setattr(corpus, "concept_embeddings", np.array([[c, (1 - c * c) ** 0.5] for c in rows], dtype=np.float32))
    toolbox = AgentToolbox(corpus, Session(), embed=lambda _text: np.array([1.0, 0.0], dtype=np.float32))
    return toolbox.search_clinical_concepts(query)["candidates"]


def test_an_id_two_rankings_hold_rises_above_one_that_leads_a_single_ranking() -> None:
    assert reciprocal_rank_fusion([["a", "b", "c"], ["d", "b"]])[0] == "b"


def test_ties_are_settled_the_same_way_every_time() -> None:
    assert reciprocal_rank_fusion([["b"], ["a"]]) == ["a", "b"]


@pytest.mark.parametrize("message", ["đau ngực, khó thở.", "Đau ngực! Khó thở", "bị (đau ngực) và khó thở?"])
def test_punctuation_ends_a_word(corpus: Corpus, message: str) -> None:
    found = corpus.lexical_concepts(message)

    assert "concept:chest_pain" in found
    assert "concept:shortness_of_breath" in found


def test_the_words_of_a_label_may_stand_apart(corpus: Corpus) -> None:
    assert corpus.lexical_concepts("nhói ở bên trái ngực") == []
    assert corpus.keyword_concepts("nhói ở bên trái ngực")[0] == "concept:chest_pain"


def test_a_word_shared_by_many_concepts_is_not_enough(corpus: Corpus) -> None:
    # "đau" is one of the two words of "đau ngực", and says little about it.
    assert "concept:chest_pain" not in corpus.keyword_concepts("tôi đau")


def test_a_concept_found_by_its_words_must_still_be_near_in_meaning(
    corpus: Corpus, monkeypatch: pytest.MonkeyPatch
) -> None:
    query = "nhói ở bên trái ngực"

    near = _search(corpus, query, {"concept:chest_pain": 0.36}, monkeypatch)
    far = _search(corpus, query, {"concept:chest_pain": 0.30}, monkeypatch)

    assert [item["concept_id"] for item in near] == ["concept:chest_pain"]
    assert far == []


def test_words_lift_a_concept_the_embedding_places_lower(corpus: Corpus, monkeypatch: pytest.MonkeyPatch) -> None:
    cosine = {"concept:chest_pain": 0.45, "concept:dizziness": 0.60, "concept:fever": 0.55}

    ranked = _search(corpus, "nhói ở bên trái ngực", cosine, monkeypatch)

    assert ranked[0]["concept_id"] == "concept:chest_pain"


def test_every_exact_alias_is_kept_beside_a_few_others(corpus: Corpus, monkeypatch: pytest.MonkeyPatch) -> None:
    exact = corpus.lexical_concepts("đau ngực, khó thở")
    others = [meta["concept_id"] for meta in corpus.concept_metadata if meta["concept_id"] not in exact][:40]

    ranked = _search(corpus, "đau ngực, khó thở", dict.fromkeys(others, 0.9), monkeypatch)

    by_confidence = {item["concept_id"]: item["confidence"] for item in ranked}
    assert {cid for cid, confidence in by_confidence.items() if confidence == "EXACT_ALIAS"} == set(exact)
    assert len(by_confidence) == len(exact) + EMBEDDING_CANDIDATES
