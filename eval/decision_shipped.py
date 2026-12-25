"""The decision step on the corpus this repository ships, which is the one the website runs.

    python -m eval.decision_shipped --out eval/results/decision_shipped_20261224.json

``decision_replay`` uses the release the labelled cases were written against.
The shipped release holds the same number of criteria, words some of them
differently and has merged five facts into others. Here a case states those
facts under their present names, its label is computed again from the shipped
criteria by the independent implementation (``golden_validator.satisfied_esi``),
and the agent decides as in ``decision_replay``: once on what a patient can
report, once more after the nurse's labelled resource count.

For every proposal it also counts the criteria that prove the level but are
written for a complaint the case does not have (``criterion_scope``): those are
not cited while another criterion proves the level.

Needs no key, no database and no network. Clinical review: none.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.services.simple_decision_record import VERIFIED, conclude_with_staff_count
from src.simple_agent.corpus import Corpus
from src.simple_agent.criterion_scope import fits, ids_to_cite
from src.simple_agent.decision import RESOURCE_COUNT_FACT_ID, awaits_staff_count, criteria_by_level, evaluate_case
from src.simple_agent.fingerprint import DECISION_POLICY_VERSION
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

from .decision_replay import MOCK, SPLITS, compare_with_label
from .run import _git_sha
from .simple_runtime.golden_validator import satisfied_esi

#: Facts of the earlier release: the fact that took them over, and the values that changed their name.
MERGED: dict[str, tuple[str, dict[str, str]]] = {
    "fact_target:burn_sensation": ("fact_target:skin_sensation", {"PAINFUL_OR_BURNING": "PAINFUL"}),
    "fact_target:oral_swelling_distribution": ("fact_target:oral_swelling_location", {
        "CHEEK_OR_FACE": "FACE", "LOCALIZED_TOOTH_OR_GUM": "TOOTH_OR_GUM",
        "TONGUE_OR_FLOOR_OF_MOUTH": "FLOOR_OF_MOUTH", "NO_SWELLING": "NONE",
    }),
    "fact_target:seizure_occurrence": ("fact_target:seizure_present", {}),
    "fact_target:urination_status": (
        "fact_target:urine_output_status", {"DECREASED": "REDUCED", "VERY_LITTLE_OR_NONE": "VERY_REDUCED"},
    ),
    "fact_target:urine_output_level": ("fact_target:urine_output_status", {"NO_URINE": "NONE"}),
}
RENAMED_VALUES = {"fact_target:oral_swelling_location": {"GUM": "TOOTH_OR_GUM"}}


def in_shipped_terms(facts: dict[str, Any]) -> dict[str, Any]:
    """``facts`` under the names of the shipped release. A fact stated under its present name wins."""
    renamed = {MERGED[fid][0]: MERGED[fid][1].get(value, value) for fid, value in facts.items() if fid in MERGED}
    return renamed | {
        fid: RENAMED_VALUES.get(fid, {}).get(value, value) for fid, value in facts.items() if fid not in MERGED
    }


def not_in_release(corpus: Corpus, facts: dict[str, Any]) -> list[str]:
    """Facts or values the release does not know: the table above would be out of date."""
    unknown = []
    for fid, value in facts.items():
        allowed = (corpus.fact_by_id.get(fid, {}).get("value_schema") or {}).get("allowed_values")
        if fid not in corpus.fact_by_id or (allowed and value not in allowed):
            unknown.append(f"{fid}={value}")
    return unknown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus = load_corpus_from_sql_bundle()
    criteria = {atom["atom_id"]: atom for atom in corpus.protocol_atoms}

    inputs, rows, labels, grounds = {}, [], Counter(), Counter()
    for split in SPLITS:
        path = MOCK / f"{split}.jsonl"
        inputs[path.as_posix()] = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for case in map(json.loads, path.read_text("utf8").splitlines()):
            state, case_id = case["expected_state"], case["case_id"]
            facts = in_shipped_terms(state["facts"])
            if unknown := not_in_release(corpus, facts):
                raise SystemExit(f"{case_id}: not in the shipped release: {unknown}")
            label = case["expected_decision"].get("esi")
            labels["same" if satisfied_esi(criteria, facts | state["clinician_only_facts"])[0] == label else "changed"] += 1

            reported = Session(facts=dict(facts), concepts=set(state["concept_ids"]))
            level = min(criteria_by_level(evaluate_case(corpus, reported)[0]), default=None)
            row = {
                "case_id": case_id, "split": split, "label": label, "renamed": bool(MERGED.keys() & state["facts"].keys()),
                "patient_report": level, "with_count": level,
            }
            count = state["clinician_only_facts"].get(RESOURCE_COUNT_FACT_ID)
            waiting = Session(facts=dict(facts), concepts=set(state["concept_ids"]))
            if count is not None and awaits_staff_count(corpus, waiting):
                conclusion = conclude_with_staff_count(
                    engine_session=waiting, corpus=corpus, session_id=case_id, resource_count=count
                )
                row["with_count"] = conclusion.proof.proposed_esi
                row["verified_with_count"] = conclusion.verification_status == VERIFIED
            rows.append(row)

            decided = waiting if "verified_with_count" in row else reported
            proven = criteria_by_level(evaluate_case(corpus, decided)[0])
            if proven:
                at_level = proven[min(proven)]
                cited = ids_to_cite(at_level, decided)
                grounds["proposals"] += 1
                grounds["criteria_proving_the_level"] += len(at_level)
                grounds["criteria_cited"] += len(cited)
                grounds["proposals_with_one_written_for_another_complaint"] += not all(fits(a, decided) for a in at_level)
                grounds["proposals_still_citing_one"] += not all(fits(a, decided) for a in cited)

    by_count = [row for row in rows if "verified_with_count" in row]
    result = {
        "scored_at": datetime.now(UTC).isoformat(),
        "commit": _git_sha(),
        "policy_version": DECISION_POLICY_VERSION,
        "corpus_release": corpus.release.as_dict(),
        "inputs": inputs,
        "cases_with_a_merged_fact": sum(row["renamed"] for row in rows),
        "labels_computed_again": dict(labels),
        "arms": {
            arm: {"all": compare_with_label(rows, arm, SPLITS)}
            | {split: compare_with_label(rows, arm, (split,)) for split in SPLITS}
            for arm in ("patient_report", "with_count")
        },
        "cases_without_a_label": {
            "cases": sum(row["label"] is None for row in rows),
            "proposals": sum(row["label"] is None and row["patient_report"] is not None for row in rows),
        },
        "proofs_after_a_count": {"cases": len(by_count), "verified": sum(row["verified_with_count"] for row in by_count)},
        "grounds": dict(grounds),
        "clinical_review": "NONE",
        "cases_detail": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf8", newline="\n")
    print(json.dumps({key: value for key, value in result.items() if key != "cases_detail"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
