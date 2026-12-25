"""Score the ways to notice an emergency in an opening message, on one labelled set.

    python -m eval.screen_openings.score --set blind --repeats 3

Every arm answers the same messages:

- ``phrases``  the listed phrases alone (V1, V2 and the older reflex), as deployed before V3;
- ``screen``   the whole deterministic screen;
- ``model``    the danger reader alone, on every message: a language model without rules;
- ``both``     what the product does: the screen, then the reader on what the screen leaves quiet.

``both`` is put together from the readings of ``model``, so the two are compared
on the same calls. A reading that is UNAVAILABLE raises nothing and is counted.
``blind`` is scored once, on committed code; the result names the commit and the
hash of the data. Labels are the ones the messages were written for.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openai import OpenAI

from src.simple_agent import emergency_screen
from src.simple_agent.danger_reader import SIGN_FOUND, UNAVAILABLE, DangerReading, read_for_danger
from src.simple_agent.prompts import DANGER_READER_SYSTEM_PROMPT

FOLDER = Path(__file__).parent
_NEVER = emergency_screen._compile("(?!)")


def wilson(part: int, whole: int, z: float = 1.96) -> list[float] | None:
    """95% interval of a proportion; it stays honest near 0 and 1 and on small sets."""
    if not whole:
        return None
    p = part / whole
    middle = p + z * z / (2 * whole)
    spread = z * math.sqrt(p * (1 - p) / whole + z * z / (4 * whole * whole))
    return [round((middle + sign * spread) / (1 + z * z / whole), 4) for sign in (-1, 1)]


def scores(rows: list[dict[str, Any]], raised: list[bool]) -> dict[str, Any]:
    hit = [row["label"] == "HIT" for row in rows]
    tp = sum(h and r for h, r in zip(hit, raised, strict=True))
    fp = sum(r and not h for h, r in zip(hit, raised, strict=True))
    fn = sum(hit) - tp
    tn = len(rows) - tp - fp - fn

    def ratio(part: int, whole: int) -> float | None:
        return round(part / whole, 4) if whole else None

    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "recall": ratio(tp, tp + fn), "recall_95": wilson(tp, tp + fn),
        "precision": ratio(tp, tp + fp), "precision_95": wilson(tp, tp + fp),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "false_alarm_rate": ratio(fp, fp + tn),
    }


def screen(message: str, *, everyday: bool = True) -> str | None:
    kept = emergency_screen._EVERYDAY, emergency_screen._ANY_EVERYDAY
    if not everyday:
        emergency_screen._EVERYDAY, emergency_screen._ANY_EVERYDAY = (), (_NEVER, _NEVER)
    try:
        signal = emergency_screen.screen_patient_message(message)
    finally:
        emergency_screen._EVERYDAY, emergency_screen._ANY_EVERYDAY = kept
    return signal.rule_id if signal else None


def read(client: OpenAI, message: str, model: str) -> tuple[DangerReading, float]:
    """One reading and its time. A rate limit is this script's doing, so only that is tried again."""
    for attempt in range(6):
        started = time.perf_counter()
        reading = read_for_danger(client, message, model=model, timeout=30)
        if reading.problem != "RateLimitError":
            break
        time.sleep(5 * (attempt + 1))
    return reading, time.perf_counter() - started


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=("dev", "blind"), required=True)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--limit", type=int, help="first N cases, to try the script")
    args = parser.parse_args()

    path = FOLDER / f"{args.set}.jsonl"
    rows = [json.loads(line) for line in path.read_text("utf8").splitlines()][: args.limit]
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src"], capture_output=True, text=True).stdout.strip()
    out = FOLDER / "results" / f"{args.set}.json"
    if args.set == "blind" and not args.limit and (dirty or out.exists()):
        raise SystemExit("the blind set is scored once, on committed source" if dirty else f"{out} exists already")

    phrases = [screen(row["message"], everyday=False) for row in rows]
    rules = [screen(row["message"]) for row in rows]
    client = OpenAI(max_retries=0)
    model = os.getenv("DEEP_TRIAGE_MODEL", "gpt-4.1-mini")
    with ThreadPoolExecutor(args.workers) as pool:
        flat = list(pool.map(lambda row: read(client, row["message"], model), rows * args.repeats))
    runs = [flat[i * len(rows):(i + 1) * len(rows)] for i in range(args.repeats)]

    raised = [[reading.status == SIGN_FOUND for reading, _ in run] for run in runs]
    both = [[bool(rule) or found for rule, found in zip(rules, run, strict=True)] for run in raised]

    def stable(answers: list[list[bool]]) -> float:
        """Share of messages every repeat answered alike."""
        return round(sum(len(set(column)) == 1 for column in zip(*answers, strict=True)) / len(rows), 4)

    seconds = sorted(took for run in runs for _, took in run)
    result = {
        "set": args.set,
        "scored_at": datetime.now(UTC).isoformat(),
        "commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "dataset_sha256": hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "reader": {"model": model, "prompt_sha256": hashlib.sha256(DANGER_READER_SYSTEM_PROMPT.encode()).hexdigest()},
        "cases": len(rows),
        "repeats": args.repeats,
        "arms": {
            "phrases": scores(rows, [bool(rule) for rule in phrases]),
            "screen": scores(rows, [bool(rule) for rule in rules]),
            "model": [scores(rows, run) for run in raised],
            "both": [scores(rows, run) for run in both],
        },
        "same_answer_in_every_repeat": {"model": stable(raised), "both": stable(both)} if args.repeats > 1 else None,
        "unavailable_readings": [sum(reading.status == UNAVAILABLE for reading, _ in run) for run in runs],
        "reader_seconds": {"median": round(seconds[len(seconds) // 2], 2), "p95": round(seconds[int(len(seconds) * 0.95)], 2)},
        "cases_detail": [
            {
                "case_id": row["case_id"], "area": row["area"], "label": row["label"], "writer": row["writer"],
                "phrases": phrases[i], "screen": rules[i],
                "model": [run[i][0].signal.rule_id if run[i][0].signal else run[i][0].status for run in runs],
            }
            for i, row in enumerate(rows)
        ],
    }
    if not args.limit:
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf8", newline="\n")
    print(json.dumps({key: value for key, value in result.items() if key != "cases_detail"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
