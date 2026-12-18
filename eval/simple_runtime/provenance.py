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
    "agent_fingerprint",
    "run_scope",
    "status",
    "written_at",
)
REQUIRED_METRICS = ("total_cases", "classified_cases")
#: The only scope that measured every declared case (``eval/run.py``).
PUBLISHABLE_SCOPE = "FULL"
#: Kept in step with ``src.simple_agent.fingerprint.FINGERPRINT_KEYS`` by a
#: test; duplicated so this gate stays a light CLI without the agent stack.
FINGERPRINT_KEYS = (
    "prompt_sha256",
    "skill_sha256",
    "policy_version",
    "policy_sha256",
    "model",
    "embedding_model",
    "index",
    "environment_sha256",
)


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
    scope = metadata.get("run_scope")
    if scope and scope != PUBLISHABLE_SCOPE:
        issues.append(f"run scope {scope} did not measure every case: only a {PUBLISHABLE_SCOPE} run is a baseline")
    fingerprint = metadata.get("agent_fingerprint") or {}
    if fingerprint:
        missing = [key for key in FINGERPRINT_KEYS if not fingerprint.get(key)]
        if missing:
            issues.append(f"metadata.agent_fingerprint lacks {', '.join(missing)}")
        if release.get("release_id") and fingerprint.get("index") not in (None, release["release_id"]):
            issues.append("metadata.agent_fingerprint.index is not the corpus release the run recorded")
    if metrics is None:
        issues.append("metrics are missing (no current_metrics.json): nothing to publish with its denominator")
        return issues
    for key in REQUIRED_METRICS:
        if metrics.get(key) in (None, 0):
            issues.append(f"metrics.{key} (denominator) is missing or zero")
    unaudited = (metrics.get("trace") or {}).get("patient_view_only") or 0
    if unaudited:
        issues.append(
            f"{unaudited} case(s) were read without their stored trace (patient view only): "
            "retrieval and tool-call measures are incomplete"
        )
    declared, scored = metadata.get("case_count"), metrics.get("total_cases")
    if isinstance(declared, int) and isinstance(scored, int) and declared != scored:
        issues.append(
            f"metrics.total_cases ({scored}) is not metadata.case_count ({declared}): not every declared case was scored"
        )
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
