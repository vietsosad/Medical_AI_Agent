"""A case is decided on every criterion its facts speak to (ADR-0005), not on those a search found."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from src.simple_agent.agent import SimpleTriageAgent
from src.simple_agent.corpus import Corpus
from src.simple_agent.decision import criteria_about, criteria_in_play, evaluate_atoms
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import AgentToolbox

BLOODY_VOMIT = "atom:esi_2_large_visible_gastrointestinal_bleeding"


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _meeting(branch: list[dict[str, Any]]) -> dict[str, Any]:
    """Values that meet the conditions of one branch."""
    step = {"GT": 1, "LT": -1}
    return {
        condition["fact_target_id"]: condition["expected_value"] + step[condition["operator"]]
        if condition.get("operator") in step
        else condition["expected_value"]
        for condition in branch
        if condition.get("operator") != "NEQ"
    }


def _first_branch(atom: dict[str, Any]) -> list[dict[str, Any]]:
    first = atom["requirements"][0]
    return first if isinstance(first, list) else [c for c in atom["requirements"] if isinstance(c, dict)]


def test_leaving_out_criteria_no_fact_speaks_to_changes_no_result(corpus: Corpus) -> None:
    sample = corpus.protocol_atoms[::12]
    levels = set()
    for one, other in zip(sample, sample[1:], strict=False):
        facts = _meeting(_first_branch(one)) | _meeting(_first_branch(other))

        about = evaluate_atoms(criteria_about(corpus, facts), facts)[0]
        everything = evaluate_atoms(corpus.protocol_atoms, facts)[0]

        assert about == everything
        levels |= {atom["decision_effect"]["candidate_esi"] for atom in about}
    assert levels == {1, 2, 3, 4, 5}


def test_no_fact_speaks_to_no_criterion(corpus: Corpus) -> None:
    assert criteria_about(corpus, {}) == []
    assert criteria_about(corpus, {"fact_target:not_in_this_release": "YES"}) == []


def test_a_proven_criterion_counts_even_if_no_search_found_it(corpus: Corpus) -> None:
    """Vomiting blood is ESI 2 by itself; the search here finds nothing at all."""

    def understanding(toolbox: AgentToolbox, _message: str) -> None:
        toolbox.finish_turn(intent="TRIAGE")

    agent = SimpleTriageAgent(
        corpus=corpus,
        embedder=lambda _text: np.zeros(1536, dtype=np.float32),
        understanding_fn=understanding,
        phraser=lambda kind, _context: kind,
    )
    session = agent.sessions["case"]
    session.concepts.add("concept:vomiting")
    session.concept_order.append("concept:vomiting")
    session.facts.update({"fact_target:vomiting_present": "YES", "fact_target:vomit_appearance": "BLOODY"})
    assert BLOODY_VOMIT not in {atom["atom_id"] for atom in criteria_in_play(corpus, session)}

    decision = agent.process_turn("case", "tôi nôn ra máu")["decision"]

    assert decision["action"] == "RETURN_MATCH"
    assert decision["matched_esi_levels"] == [2]
    assert BLOODY_VOMIT in {atom["atom_id"] for atom in decision["matched_atoms"]}
    # The proof and the handoff cite from this list.
    assert BLOODY_VOMIT in session.seen_atom_ids


def test_criteria_that_may_decide_do_not_all_choose_the_questions(corpus: Corpus) -> None:
    """Many criteria speak to a pain score; one may decide, but none of them starts asking on its own."""
    session = Session(facts={"fact_target:pain_severity": 3})

    may_decide = {atom["atom_id"] for atom in criteria_about(corpus, session.facts)}
    may_ask = {atom["atom_id"] for atom in criteria_in_play(corpus, session)}

    assert may_decide - may_ask
