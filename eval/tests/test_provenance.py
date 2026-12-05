"""Provenance gate for evaluation snapshots (roadmap P0)."""

from __future__ import annotations

import pytest

from eval.simple_runtime.provenance import provenance_issues
from eval.simple_runtime.report import verdict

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
METRICS = {"total_cases": 30, "classified_cases": 29}


def test_a_fully_described_completed_run_is_publishable() -> None:
    assert provenance_issues(COMPLETE_METADATA, METRICS) == []


def test_the_legacy_complete_status_is_not_a_runner_status() -> None:
    issues = provenance_issues({**COMPLETE_METADATA, "status": "COMPLETE"}, METRICS)

    assert any("'COMPLETE' is not a status the runner writes" in issue for issue in issues)


@pytest.mark.parametrize("missing", ["corpus_release", "dataset_sha256", "case_count", "git_sha"])
def test_missing_provenance_blocks_publication(missing: str) -> None:
    metadata = {key: value for key, value in COMPLETE_METADATA.items() if key != missing}

    assert f"metadata.{missing} is missing" in provenance_issues(metadata, METRICS)


def test_a_simulation_corpus_or_a_missing_denominator_blocks_publication() -> None:
    simulation = {**COMPLETE_METADATA, "corpus_release": {**COMPLETE_METADATA["corpus_release"], "includes_non_clinical_criteria": True}}

    assert provenance_issues(simulation, METRICS)
    assert "metrics.classified_cases (denominator) is missing or zero" in provenance_issues(
        COMPLETE_METADATA, {"total_cases": 30, "classified_cases": 0}
    )


def test_the_verdict_refuses_an_unknown_status() -> None:
    with pytest.raises(ValueError):
        verdict({}, [], "COMPLETE", "DETERMINISTIC_ONLY")
