"""How long does the deterministic danger screen take on one message?

    python -m eval.screen_latency --out eval/results/screen_latency_20261225.json

The 590 opening messages of the synthetic set, each screened once per pass, in
a new order every pass, one at a time in one process. The two warm-up calls
are not counted. This is the time of the screen alone: no network, no
database, no model.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from src.simple_agent.emergency_screen import screen_patient_message

CASES = Path("eval/generated_mock_v2")
SPLITS = ("train", "validation", "test", "needs_medical_review")


def passes(messages: list[str], count: int) -> list[list[float]]:
    for warm_up in ("làm nóng", "lam nong"):
        screen_patient_message(warm_up)
    result = []
    for number in range(count):
        order = random.Random(number).sample(messages, len(messages))
        took = []
        for message in order:
            start = time.perf_counter()
            screen_patient_message(message)
            took.append(1000 * (time.perf_counter() - start))
        result.append(sorted(took))
    return result


def summary(took: list[float]) -> dict[str, float]:
    """``took`` is sorted."""
    ranks = {"median_ms": 0.5, "p95_ms": 0.95, "p99_ms": 0.99}
    return {name: round(took[int(share * len(took))], 3) for name, share in ranks.items()} | {"max_ms": round(took[-1], 3)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--passes", type=int, default=10)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    messages = [
        json.loads(line)["presentation"]["initial_message"]
        for split in SPLITS
        for line in (CASES / f"{split}.jsonl").read_text("utf-8").splitlines()
    ]
    runs = passes(messages, args.passes)
    result = {
        "commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip(),
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": f"{platform.processor()} · Python {platform.python_version()}",
        "messages": len(messages),
        "characters_median": sorted(map(len, messages))[len(messages) // 2],
        "all_passes": summary(sorted(time_ for run in runs for time_ in run)),
        "each_pass": [summary(run) for run in runs],
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
