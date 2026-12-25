"""Is what the agent writes down after the first message what the patient said?

    python -m eval.first_turn.score --out eval/results/first_turn_20261225.json

``outputs_20261224.jsonl`` holds one run of the product (gpt-4.1-mini, code as
of ``ba3749b``) over 60 development openings that no danger phrase stops. A
recorded fact is compared with the case label. The labels leave out what no
criterion of the case needed, so 35 recorded facts have none; those were read
against the message one by one (``readings.json``).

What the agent left unrecorded is not measured: most labelled facts are only
told in later answers. Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.screen_openings.score import wilson
from src.simple_agent.misreadings import misreading

FOLDER = Path(__file__).parent
CASES = Path("eval/generated_mock_v2")
SPLITS = ("train", "validation")
#: The labels were written before these fields were merged into others.
RENAMED = {
    "fact_target:burn_sensation": "fact_target:skin_sensation",
    "fact_target:oral_swelling_distribution": "fact_target:oral_swelling_location",
    "fact_target:seizure_occurrence": "fact_target:seizure_present",
    "fact_target:urination_status": "fact_target:urine_output_status",
    "fact_target:urine_output_level": "fact_target:urine_output_status",
}


def same(told: Any, label: Any) -> bool:
    if isinstance(told, int | float) and isinstance(label, int | float):
        return abs(told - label) < 0.05
    return bool(told == label)


def judged(output: dict[str, Any], case: dict[str, Any], read: dict[str, Any]) -> list[dict[str, Any]]:
    """Every fact the agent recorded, with whose judgement says it is right."""
    labels = {RENAMED.get(fact, fact): value for fact, value in case["expected_state"]["facts"].items()}
    opening = case["presentation"]["initial_message"]
    rows = []
    for fact, value in output["facts"].items():
        if fact in labels:
            source, verdict = "label", "right" if same(value, labels[fact]) else "wrong"
        else:
            source, verdict = "reading", read[fact]["reading"]
        refused_now = misreading(fact, value, opening) is not None
        rows.append(
            {
                "case_id": output["case_id"],
                "fact": fact,
                "value": value,
                "source": source,
                "verdict": verdict,
                "refused_now": refused_now,
            }
        )
    return rows


def right(rows: list[dict[str, Any]]) -> dict[str, Any]:
    part = sum(row["verdict"] == "right" for row in rows)
    return {"right": part, "of": len(rows), "share": round(part / len(rows), 4), "ci95": wilson(part, len(rows))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    cases = {
        case["case_id"]: case
        for split in SPLITS
        for case in map(json.loads, (CASES / f"{split}.jsonl").read_text("utf-8").splitlines())
    }
    outputs = [json.loads(line) for line in (FOLDER / "outputs_20261224.jsonl").read_text("utf-8").splitlines()]
    readings = json.loads((FOLDER / "readings.json").read_text("utf-8"))
    rows = [row for out in outputs for row in judged(out, cases[out["case_id"]], readings.get(out["case_id"], {}))]
    result = {
        "openings": len(outputs),
        "next_step": dict(Counter(out["action"] for out in outputs)),
        "recorded_facts": right(rows),
        "with_a_label": right([row for row in rows if row["source"] == "label"]),
        "read_by_hand": dict(Counter(row["verdict"] for row in rows if row["source"] == "reading")),
        "refused_by_misreadings_py": dict(Counter(row["verdict"] for row in rows if row["refused_now"])),
        "without_the_refused": right([row for row in rows if not row["refused_now"]]),
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip(),
        "scored_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf-8")
    for row in rows:
        if row["verdict"] != "right":
            print(
                f"{row['verdict']:8} {row['source']:8} {'refused now' if row['refused_now'] else '':12} {row['case_id']} {row['fact']} = {row['value']}"
            )


if __name__ == "__main__":
    main()
