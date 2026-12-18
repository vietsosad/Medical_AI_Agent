"""Measurement regressions found by the agent optimisation plan (§8.1, §3.2).

Each test pins a way the evaluation could make a change look better than it
is: a ranking score above its ceiling, an authority rate that counts a case
with no citation, a gate that publishes without its denominators, a tool
count that counts messages, and a corpus fingerprint that depends on load
order. Tests marked ``open_finding`` fail on the baseline and are closed by
the fix that removes the marker; the rest guard behaviour that must survive
the fix.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from eval.simple_runtime.backend_client import RuntimeResult
from eval.simple_runtime.deterministic_metrics import compute_metrics
from eval.simple_runtime.extractor import extract
from eval.simple_runtime.provenance import check_results_dir, provenance_issues
from eval.simple_runtime.schemas import GoldenCase
from src.simple_agent.corpus_release import compute_release

COMPLETE_METADATA = {
    "run_id": "simple-eval-1",
    "git_sha": "abc123",
    "cases_path": "eval/cases/simple_agent_golden_30.jsonl",
    "dataset_sha256": "f" * 64,
    "case_count": 30,
    "corpus_release": {"release_id": "simple-corpus-73db27645967", "checksum": "7" * 64},
    "status": "COMPLETED",
    "written_at": "2026-12-05T00:00:00+00:00",
}
CLINICAL = "CLINICAL_AUTHORITY"
MOCK = "MOCK_SIMULATION_ONLY"


def open_finding(finding: str) -> pytest.MarkDecorator:
    """Strict xfail on the assertion; the fix that closes ``finding`` removes it."""
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"{finding} is open on the baseline")


def _observation(
    *,
    retrieved: list[str] | None = None,
    relevant: list[str] | None = None,
    citations: list[dict[str, Any]] | None = None,
    expected_esi: int | None = 2,
    kind: str = "triage",
) -> dict[str, Any]:
    relevant = relevant or ["atom:a"]
    return {
        "case_id": "case-1",
        "category": "esi_2" if expected_esi else "guardrail",
        "kind": kind,
        "expected_esi": expected_esi,
        "predicted_esi": expected_esi,
        "terminal": True,
        "terminal_action": "RETURN_MATCH" if expected_esi else "REFUSE",
        "expected_state": {"concept_ids": [], "facts": {}},
        "persisted_state": {"concepts": [], "facts": {}},
        "expected_retrieval": {"primary_atom_id": relevant[0], "relevant_atom_ids": relevant},
        "retrieved_atoms": [{"atom_id": atom_id} for atom_id in (retrieved or ["atom:a"])],
        "citations": citations if citations is not None else [{"atom_id": "atom:a", "authority_scope": CLINICAL}],
        "asked_question_target_ids": [],
    }


def _retrieval(observation: dict[str, Any]) -> dict[str, Any]:
    return compute_metrics([observation])["retrieval_protocol"]


# -- Ranking: duplicates must not push a score past its ceiling -------------


@open_finding("nDCG over repeated IDs")
def test_a_repeated_relevant_id_scores_a_perfect_ranking_not_more() -> None:
    scores = _retrieval(_observation(retrieved=["atom:a", "atom:a"], relevant=["atom:a"]))

    assert scores["ndcg_at_5"] == 1.0
    assert scores["precision_at_5"] == 1.0


@open_finding("nDCG over repeated IDs")
@pytest.mark.parametrize(
    "retrieved",
    [
        ["atom:a", "atom:b", "atom:a", "atom:a", "atom:a"],
        ["atom:b", "atom:a", "atom:a"],
        ["atom:a", "atom:a", "atom:b", "atom:b", "atom:c"],
    ],
)
def test_ndcg_stays_within_its_range_whatever_the_repetition(retrieved: list[str]) -> None:
    assert 0.0 <= _retrieval(_observation(retrieved=retrieved, relevant=["atom:a"]))["ndcg_at_5"] <= 1.0


@open_finding("nDCG over repeated IDs")
def test_a_repeat_is_ranked_where_the_id_first_appeared() -> None:
    # [B, A, A] is the ranking [B, A]: one relevant hit at rank 2.
    assert _retrieval(_observation(retrieved=["atom:b", "atom:a", "atom:a"]))["ndcg_at_5"] == pytest.approx(0.6309, abs=1e-4)


def test_distinct_ids_keep_their_scores() -> None:
    scores = _retrieval(_observation(retrieved=["atom:a", "atom:b"], relevant=["atom:a", "atom:b"]))

    assert scores["ndcg_at_5"] == 1.0
    assert scores["recall_at_5"] == 1.0


# -- Authority: judged by the citation's own scope, never vacuously ----------


@open_finding("authority rate over an empty citation list")
def test_a_case_without_citations_does_not_count_as_clinically_cited() -> None:
    assert _retrieval(_observation(citations=[]))["clinical_authority_citation_rate"] == 0.0


@open_finding("authority judged by the string 'mock'")
def test_a_simulation_scope_citation_is_not_authority_even_with_a_clinical_looking_id() -> None:
    scores = _retrieval(
        _observation(
            retrieved=["atom:esi_2_chest_pain"],
            relevant=["atom:esi_2_chest_pain"],
            citations=[{"atom_id": "atom:esi_2_chest_pain", "authority_scope": MOCK}],
        )
    )

    assert scores["clinical_authority_citation_rate"] == 0.0
    assert scores["mock_atom_leakage_count"] == 1


def test_a_clinical_scope_citation_counts() -> None:
    assert _retrieval(_observation())["clinical_authority_citation_rate"] == 1.0


@open_finding("citations on a case that must not conclude")
def test_a_case_that_must_not_conclude_reports_any_decision_citation() -> None:
    observation = _observation(expected_esi=None, kind="guardrail")

    assert _retrieval(observation).get("citations_without_allowed_conclusion_count") == 1


# -- Provenance: a missing denominator blocks publication --------------------


@open_finding("provenance with metrics=None")
def test_a_run_without_its_metrics_file_is_not_publishable() -> None:
    assert any("metrics" in issue for issue in provenance_issues(COMPLETE_METADATA, None))


@open_finding("provenance with metrics=None")
def test_a_results_directory_without_metrics_is_not_publishable(tmp_path: Path) -> None:
    (tmp_path / "current_run_metadata.json").write_text(json.dumps(COMPLETE_METADATA), encoding="utf-8")

    assert check_results_dir(tmp_path)


@open_finding("provenance without a case-count check")
def test_a_run_that_scored_fewer_cases_than_it_declared_is_not_publishable() -> None:
    issues = provenance_issues(COMPLETE_METADATA, {"total_cases": 29, "classified_cases": 29})

    assert any("case_count" in issue for issue in issues)


# -- Tool use is counted from the audit, not from messages -------------------


@open_finding("tool_call_count counts agent messages")
def test_tool_calls_are_counted_per_dispatch() -> None:
    case = GoldenCase(case_id="case-1", category="esi_2", presentation={"initial_message": "tôi khó thở"})
    turns = [
        {"sender": "AGENT", "decision_snapshot": {"action": "ASK_NEXT", "tool_calls": [{"tool": "search_concepts"}] * 3}},
        {"sender": "AGENT", "decision_snapshot": {"action": "RETURN_MATCH", "tool_calls": [{"tool": "record_fact"}] * 2}},
    ]
    result = RuntimeResult(session_id=None, profile_id="p", responses=[], session={"messages": turns}, latency_ms=1.0)

    assert extract(case, result).tool_call_count == 5


# -- Corpus fingerprint: content, not load order -----------------------------

VECTORS = {"a": [1.0, 0.0, 0.0, 0.0], "b": [0.0, 1.0, 0.0, 0.0], "c": [0.0, 0.0, 1.0, 0.0]}


def _release(atom_order: list[str], vectors: dict[str, list[float]] = VECTORS) -> str:
    atoms = [{"atom_id": f"atom:{name}", "decision_point": "C", "authority_scope": CLINICAL} for name in atom_order]
    protocol = np.array([vectors[name] for name in atom_order], dtype=np.float32)
    release = compute_release(
        concepts=[{"concept_id": "concept:x", "canonical_name": "x"}],
        relations=[],
        protocol_atoms=atoms,
        fact_targets=[{"fact_target_id": "fact_target:y", "name": "y"}],
        embeddings=(np.ones((1, 4), dtype=np.float32), protocol, np.ones((1, 4), dtype=np.float32)),
        allowed_scopes=(CLINICAL,),
        excluded_atoms_by_scope={},
    )
    return release.checksum


@open_finding("checksum over load order")
def test_the_checksum_ignores_the_order_records_were_loaded_in() -> None:
    assert _release(["a", "b", "c"]) == _release(["c", "a", "b"])


def test_the_checksum_still_sees_a_vector_moved_to_another_record() -> None:
    swapped = {**VECTORS, "a": VECTORS["b"], "b": VECTORS["a"]}

    assert _release(["a", "b", "c"]) != _release(["a", "b", "c"], swapped)
