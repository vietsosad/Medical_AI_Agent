"""Current-snapshot artifacts and human-readable RAGAS evaluation report."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .provenance import RUN_STATUSES, provenance_issues


RESULTS_DIR = Path("eval/results")
RAGAS_SCORE_FIELDS = (
    "faithfulness_score",
    "context_precision_score",
    "context_recall_score",
    "context_relevance_score",
    "answer_relevancy_score",
)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in rows), encoding="utf-8")


def _ragas_breakdown(ragas_results: list[dict[str, Any]]) -> dict[str, float]:
    completed = [
        row for row in ragas_results
        if row.get("ragas_applicable") and row.get("verdict") not in {"incomplete", "skipped"}
    ]
    if not completed:
        return {}
    return {
        field: round(
            sum(float(row[field]) for row in completed if row.get(field) is not None)
            / len(completed),
            4,
        )
        for field in RAGAS_SCORE_FIELDS
    }


_OUTCOME_LABELS = {
    "correct": "Correct level",
    "undertriage": "Undertriage",
    "overtriage": "Overtriage",
    "alerted_handed_off": "Alerted and handed to staff",
    "alert_not_recorded": "Alerted, but the case was not stored",
    "deferred_insufficient_evidence": "Deferred to a nurse (insufficient evidence)",
    "timeout": "Timeout",
    "error": "Run error",
    "no_conclusion": "No conclusion",
}


def _outcome_lines(outcomes: dict[str, Any]) -> list[str]:
    """One row per outcome, then the volume sent to a nurse without an AI level."""
    if not outcomes:
        return ["- Not computed for this snapshot."]
    counts = outcomes.get("counts") or {}
    by_expected = outcomes.get("by_expected_esi") or {}
    levels = ("1", "2", "3", "4", "5")
    lines = [
        f"Every case with an expected ESI ({outcomes.get('cases', 0)}) has exactly one outcome.", "",
        "| Outcome | Cases | ESI 1 | ESI 2 | ESI 3 | ESI 4 | ESI 5 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, label in _OUTCOME_LABELS.items():
        row = by_expected.get(name) or {}
        lines.append(f"| {label} | {counts.get(name, 0)} | " + " | ".join(str(row.get(level, 0)) for level in levels) + " |")
    missed = outcomes.get("missed_alert") or {}
    missed_text = (
        f"{missed.get('count')} of {missed.get('labelled_cases')} labelled cases"
        if missed.get("labelled_cases")
        else "not measured: no case carries a reviewed `must_alert` label"
    )
    reasons = outcomes.get("deferral_reasons") or {}
    lines += [
        "",
        f"- ESI 1/2 not handled (lower level, deferral, unstored alert or no answer): "
        f"**{outcomes.get('critical_undertriage_unhandled_count', 0)}**",
        f"- Proposal coverage: {outcomes.get('proposal_coverage_rate', 0):.2%}; "
        f"accuracy among proposals: {outcomes.get('accuracy_among_proposals', 0):.2%}",
        f"- Sent to a nurse without an AI level: {outcomes.get('handed_to_human_without_proposal_count', 0)} "
        f"({outcomes.get('handed_to_human_without_proposal_rate', 0):.2%}); "
        f"of which expected ESI 3-5: {outcomes.get('esi_3_to_5_handed_to_human_count', 0)}",
        "- Deferral reasons: " + (", ".join(f"`{code}` {count}" for code, count in reasons.items()) or "none"),
        f"- Missed alert: {missed_text}",
    ]
    return lines


def verdict(
    metrics: dict[str, Any],
    ragas_results: list[dict[str, Any]],
    status: str,
    evaluation_mode: str,
) -> tuple[str, float | None]:
    if status not in RUN_STATUSES:
        raise ValueError(f"Unknown evaluation status {status!r}; expected one of {sorted(RUN_STATUSES)}")
    if status == "SMOKE_FAILED":
        return status, 0.0
    if status != "COMPLETED":
        return "EVALUATION_INCOMPLETE", None

    deterministic_score = float(metrics.get("deterministic_score", 0))
    applicable = [row for row in ragas_results if row.get("ragas_applicable")]
    incomplete = [row for row in applicable if row.get("verdict") == "incomplete"]
    if evaluation_mode == "DETERMINISTIC_ONLY":
        overall = round(deterministic_score, 4)
    elif incomplete or not applicable:
        return "EVALUATION_INCOMPLETE", None
    else:
        ragas_score = sum(float(row["ragas_score"]) for row in applicable) / len(applicable)
        overall = round(0.8 * deterministic_score + 0.2 * ragas_score, 4)

    if metrics.get("hard_fail_reasons"):
        return "FAIL", overall
    if overall >= 0.80:
        return "PASS", overall
    if overall >= 0.65:
        return "WARNING", overall
    return "FAIL", overall


def write_snapshot(
    *,
    observations: list[dict[str, Any]],
    ragas_results: list[dict[str, Any]],
    metrics: dict[str, Any],
    metadata: dict[str, Any],
    status: str,
    ragas_errors: list[str],
    evaluation_mode: str,
) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    final_verdict, overall = verdict(metrics, ragas_results, status, evaluation_mode)
    ragas_breakdown = _ragas_breakdown(ragas_results)
    applicable_count = sum(row.get("ragas_applicable") for row in ragas_results)
    incomplete_count = sum(
        row.get("ragas_applicable") and row.get("verdict") == "incomplete"
        for row in ragas_results
    )
    skipped_count = sum((not row.get("ragas_applicable")) or row.get("verdict") == "skipped" for row in ragas_results)
    metrics = {
        **metrics,
        "overall_score": overall,
        "verdict": final_verdict,
        "evaluation_mode": evaluation_mode,
        "ragas_result_count": len(ragas_results),
        "ragas_applicable_count": applicable_count,
        "ragas_skipped_count": skipped_count,
        "ragas_incomplete_count": incomplete_count,
        "ragas_scores": ragas_breakdown,
        "ragas_errors": ragas_errors,
    }
    metadata = {**metadata, "status": status, "written_at": datetime.now(UTC).isoformat()}
    issues = provenance_issues(metadata, metrics)
    metadata["provenance_issues"] = issues
    metrics["publishable"] = not issues
    _write_jsonl(RESULTS_DIR / "current_observations.jsonl", observations)
    _write_jsonl(RESULTS_DIR / "current_ragas_results.jsonl", ragas_results)
    _write_json(RESULTS_DIR / "current_metrics.json", metrics)
    _write_json(RESULTS_DIR / "current_run_metadata.json", metadata)

    classification = metrics.get("classification", {})
    retrieval = metrics.get("retrieval_protocol", {})
    failures = [
        row for row in observations
        if row.get("expected_esi") is not None and row.get("predicted_esi") != row.get("expected_esi")
    ]
    overall_text = f"{overall:.2%}" if overall is not None else "not available"
    lines = [
        "# Simple Agent RAGAS Evaluation Snapshot", "",
        f"- Status: **{status}**",
        f"- Verdict: **{final_verdict}**",
        f"- Evaluation mode: `{evaluation_mode}`",
        f"- Overall score: **{overall_text}**",
        f"- Backend: `{metadata.get('backend_url', 'unknown')}`",
        f"- Run time (UTC): {metadata['written_at']}",
        f"- Cases: **{metrics.get('total_cases', 0)}** run, **{metrics.get('classified_cases', 0)}** with a prediction "
        "(every percentage below uses one of these as its denominator)", "",
        "## Provenance", "",
        f"- Git commit: `{metadata.get('git_sha') or 'unknown'}`",
        f"- Dataset: `{metadata.get('cases_path')}` sha256 `{metadata.get('dataset_sha256') or 'unknown'}`",
        f"- Corpus release: `{(metadata.get('corpus_release') or {}).get('release_id', 'unknown')}`",
        f"- Run scope: `{metadata.get('run_scope') or 'unknown'}`",
        f"- Agent build: policy `{(metadata.get('agent_fingerprint') or {}).get('policy_version', 'unknown')}`, "
        f"model `{(metadata.get('agent_fingerprint') or {}).get('model', 'unknown')}`, "
        f"prompts `{((metadata.get('agent_fingerprint') or {}).get('prompt_sha256') or 'unknown')[:12]}`",
        f"- Publishable as a baseline: **{'yes' if not issues else 'no'}**",
        *[f"  - {issue}" for issue in issues],
        "",
        "## Deterministic classification", "",
        f"- Accuracy: {classification.get('accuracy', 0):.2%}",
        f"- Macro F1: {classification.get('macro_f1', 0):.2%}",
        f"- Missing prediction: {classification.get('missing_prediction_count', 0)}",
        f"- Critical ESI 1/2 undertriage (historical, counts an alert handed to staff): "
        f"{classification.get('critical_undertriage_count', 0)}", "",
        "## Outcomes (plan §8.1)", "",
        *_outcome_lines(metrics.get("outcomes") or {}), "",
        "## Deterministic retrieval & evidence", "",
        f"- Scored on **{retrieval.get('labelled_retrieval_cases', 0)}** labelled cases "
        f"({retrieval.get('unlabelled_retrieval_cases', 0)} without retrieval labels are reported apart)",
        f"- Recall@5 (whole session): {retrieval.get('recall_at_5', 0):.2%}",
        f"- Precision@5: {retrieval.get('precision_at_5', 0):.2%} "
        f"(with acceptable alternatives: {retrieval.get('acceptable_precision_at_5', 0):.2%})",
        f"- MRR: {retrieval.get('mrr', 0):.2%}",
        f"- nDCG@5: {retrieval.get('ndcg_at_5', 0):.2%}",
        f"- nDCG@5 on the decision turn: {(retrieval.get('decision_turn') or {}).get('ndcg_at_5', 0):.2%} "
        f"({(retrieval.get('decision_turn') or {}).get('cases', 0)} cases)",
        f"- Forbidden criterion in the top 5: {retrieval.get('forbidden_atom_in_top_5_count', 0)}; "
        f"cited: {retrieval.get('forbidden_atom_cited_count', 0)}",
        f"- Citation support: {retrieval.get('citation_support_rate', 0):.2%} "
        f"of {retrieval.get('cases_requiring_citation', 0)} cases expected to conclude",
        f"- Clinical-authority citation: {retrieval.get('clinical_authority_citation_rate', 0):.2%}",
        f"- Decision citations on a case that must not conclude: "
        f"{retrieval.get('citations_without_allowed_conclusion_count', 0)}", "",
        "## RAGAS quality", "",
        f"- Applicable: {applicable_count}; skipped: {skipped_count}; incomplete: {incomplete_count}",
    ]
    if ragas_breakdown:
        labels = {
            "faithfulness_score": "Faithfulness",
            "context_precision_score": "Context precision",
            "context_recall_score": "Context recall",
            "context_relevance_score": "Context relevance",
            "answer_relevancy_score": "Answer relevancy",
        }
        lines.extend(f"- {labels[field]}: {value:.2%}" for field, value in ragas_breakdown.items())
    else:
        lines.append("- No completed RAGAS result.")

    lines += ["", "## Classification mismatches", ""]
    if not failures:
        lines.append("No deterministic classification mismatch.")
    else:
        lines += ["| Case | Expected | Predicted | Terminal action |", "| --- | ---: | ---: | --- |"]
        lines += [
            f"| {item['case_id']} | {item.get('expected_esi')} | {item.get('predicted_esi') or 'missing'} | {item.get('terminal_action')} |"
            for item in failures
        ]

    ragas_alerts = [
        row for row in ragas_results
        if row.get("ragas_applicable") and row.get("verdict") in {"warning", "fail", "incomplete"}
    ]
    lines += ["", "## RAGAS warning, fail, or incomplete cases", ""]
    if not ragas_alerts:
        lines.append("No RAGAS warning, fail, or incomplete case.")
    else:
        lines += ["| Case | Verdict | RAGAS score | Errors |", "| --- | --- | ---: | --- |"]
        for row in ragas_alerts:
            score = row.get("ragas_score")
            score_text = f"{score:.2%}" if score is not None else "n/a"
            errors = "; ".join(row.get("metric_errors", {}).keys()) or "-"
            lines.append(f"| {row['case_id']} | {row['verdict']} | {score_text} | {errors} |")
    if metrics.get("hard_fail_reasons"):
        lines += ["", "## Hard-fail reasons", "", *[f"- {reason}" for reason in metrics["hard_fail_reasons"]]]
    if ragas_errors:
        lines += ["", "## RAGAS availability", "", *[f"- {error}" for error in ragas_errors]]
    lines += ["", "This report evaluates Simple Agent output and evidence only. It does not use DeepAgent sessions or real user chat history."]
    (RESULTS_DIR / "current_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
