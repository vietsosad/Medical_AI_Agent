"""Provenance gate for evaluation snapshots (roadmap P0, 05/12/2026).

A number is publishable only with its denominator, the exact code, dataset and
corpus it was measured on, and a run status the runner actually writes. The
snapshot committed on 2026-09-01 fails this gate: its status reads
``COMPLETE`` -- a value ``eval/run.py`` never writes (it writes ``COMPLETED``)
-- and it records no corpus release or dataset checksum, so it cannot be
reproduced and must not be quoted as a baseline.

Usage::

    python -m eval.simple_runtime.provenance            # checks eval/results
    python -m eval.simple_runtime.provenance some/dir
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

#: The only statuses ``eval/run.py`` writes.
RUN_STATUSES = frozenset({"COMPLETED", "SMOKE_FAILED", "EVALUATION_INCOMPLETE"})

REQUIRED_METADATA = (
    "run_id",
    "git_sha",
    "cases_path",
    "dataset_sha256",
    "case_count",
    "corpus_release",
    "status",
    "written_at",
)
REQUIRED_METRICS = ("total_cases", "classified_cases")


def provenance_issues(metadata: dict[str, Any], metrics: dict[str, Any] | None = None) -> list[str]:
    """Every reason this snapshot cannot be published as a baseline."""
    issues: list[str] = []
    status = metadata.get("status")
    if status not in RUN_STATUSES:
        issues.append(f"status {status!r} is not a status the runner writes ({', '.join(sorted(RUN_STATUSES))})")
    elif status != "COMPLETED":
        issues.append(f"run did not complete (status {status})")
    for key in REQUIRED_METADATA:
        if metadata.get(key) in (None, "", {}):
            issues.append(f"metadata.{key} is missing")
    release = metadata.get("corpus_release") or {}
    if release and not (release.get("release_id") and release.get("checksum")):
        issues.append("metadata.corpus_release has no release_id/checksum")
    if release.get("includes_non_clinical_criteria"):
        issues.append("corpus release admitted non-clinical criteria (simulation-only run)")
    if metadata.get("corpus_drift_warning"):
        issues.append("corpus drifted from the dataset manifest")
    if metrics is not None:
        for key in REQUIRED_METRICS:
            if metrics.get(key) in (None, 0):
                issues.append(f"metrics.{key} (denominator) is missing or zero")
    return issues


def check_results_dir(results_dir: Path) -> list[str]:
    metadata_path = results_dir / "current_run_metadata.json"
    if not metadata_path.exists():
        return [f"{metadata_path} does not exist"]
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metrics_path = results_dir / "current_metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else None
    return provenance_issues(metadata, metrics)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    results_dir = Path(args[0]) if args else Path("eval/results")
    issues = check_results_dir(results_dir)
    if not issues:
        print(f"{results_dir}: provenance complete -- publishable with its denominators.")
        return 0
    print(f"{results_dir}: NOT publishable as a baseline:")
    for issue in issues:
        print(f"  - {issue}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
