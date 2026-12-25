"""How often would the product stop an ordinary interview? Measured on ESI 3-5 cases.

    python -m eval.screen_openings.low_acuity

Every message of a case labelled ESI 3, 4 or 5 in ``eval/generated_mock_v2``
goes the way of the live agent: the phrase screen, then the danger reader with
the question that was asked. A raise is not always wrong - the label is about
the whole case, and "đi ngoài phân đen" on its own deserves a look - so every
raised message is written to the result for reading. The rules and the reader
were tried on ``train`` and ``validation`` while they were written; the other
two files were not used for the reader.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from openai import OpenAI

from src.simple_agent.danger_reader import SIGN_FOUND, UNAVAILABLE
from src.simple_agent.emergency_screen import screen_patient_message
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle

from .score import read, wilson

FOLDER = Path(__file__).parent
CASES = FOLDER.parent / "generated_mock_v2"
FILES = {"used_while_writing": ("train", "validation"), "not_used_for_the_reader": ("test", "needs_medical_review")}


def messages() -> list[dict[str, str | None]]:
    """The opening and every answer of the ESI 3-5 cases, with the question each answer replies to."""
    facts = load_corpus_from_sql_bundle().fact_by_id
    rows: list[dict[str, str | None]] = []
    for group, names in FILES.items():
        for name in names:
            for line in (CASES / f"{name}.jsonl").read_text("utf8").splitlines():
                case = json.loads(line)
                if case["category"] not in ("esi_3", "esi_4", "esi_5"):
                    continue
                common = {"group": group, "case_id": case["case_id"], "category": case["category"]}
                rows.append({**common, "kind": "opening", "question": None, "message": case["presentation"]["initial_message"]})
                told: set[str] = set()
                for fact_id, answer in case["adaptive_dialogue"]["answers_by_fact_target"].items():
                    if not isinstance(answer, str) or "chưa rõ" in answer or answer in told:
                        continue
                    told.add(answer)
                    question = f"Bạn cho biết thêm: {facts[fact_id]['name'] if fact_id in facts else fact_id}?"
                    rows.append({**common, "kind": "answer", "question": question, "message": answer})
    return rows


def main() -> None:
    rows = messages()
    client, model = OpenAI(max_retries=0), os.getenv("DEEP_TRIAGE_MODEL", "gpt-4.1-mini")

    def reading(row: dict[str, str | None]) -> str | None:
        """The rule that raised the message, UNAVAILABLE, or None."""
        signal = screen_patient_message(row["message"])
        if signal is not None:
            return signal.rule_id
        found, _ = read(client, row["message"], model, question=row["question"])
        return found.signal.rule_id if found.status == SIGN_FOUND else (UNAVAILABLE if found.status == UNAVAILABLE else None)

    with ThreadPoolExecutor(24) as pool:
        raised = list(pool.map(reading, rows))

    groups = {}
    for group in FILES:
        shown = {}
        for kind in ("opening", "answer"):
            marks = [mark for row, mark in zip(rows, raised, strict=True) if row["group"] == group and row["kind"] == kind]
            hits = sum(mark not in (None, UNAVAILABLE) for mark in marks)
            by = Counter("reader" if mark.startswith("SA_READER") else "screen" for mark in marks if mark not in (None, UNAVAILABLE))
            shown[kind] = {"messages": len(marks), "raised": hits, "share_95": wilson(hits, len(marks)), **by, "unavailable": marks.count(UNAVAILABLE)}
        shown["cases"] = len({row["case_id"] for row in rows if row["group"] == group})
        groups[group] = shown
    result = {
        "measured_at": datetime.now(UTC).isoformat(),
        "commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "reader_model": model,
        "groups": groups,
        "raised_messages": [{**row, "rule": mark} for row, mark in zip(rows, raised, strict=True) if mark],
        "clinical_review": "NONE",
    }
    (FOLDER / "results" / "low_acuity.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf8", newline="\n")
    print(json.dumps(groups, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
