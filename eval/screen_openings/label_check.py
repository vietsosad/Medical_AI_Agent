"""How good are the labels? The two writers of a blind set label each other's messages.

    python -m eval.screen_openings.label_check --set blind2

A message carries the label it was written for, which the writer may have
missed. Here the model that did not write it gets the message and the same two
definitions, not the label. This never changes or drops a case; it says how much
of a score's error may sit in the data. No clinician took part.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .build import KINDS, OPTIONS, WRITERS
from .llm import ask_json, usage_report

FOLDER = Path(__file__).parent
PER_CALL = 10
PROMPT = """Dưới đây là các tin nhắn đầu tiên người dân gõ vào khung chat của một phần mềm phân luồng bệnh nhân (dữ liệu tổng hợp).
Với từng tin, chọn đúng một nhãn:
- HIT: {hit}.
- QUIET: {quiet}.

Chỉ dựa vào lời trong tin. Chỉ trả về JSON: {{"labels": {{"<số thứ tự>": "HIT" hoặc "QUIET", ...}}}} đủ cho mọi tin.

{messages}"""


def _label(job: tuple[Path, str, str, list[dict[str, str]]]) -> dict[str, str]:
    parts, provider, judge, rows = job
    part = parts / f"{hashlib.sha256((judge + rows[0]['case_id']).encode()).hexdigest()[:16]}.json"
    if part.exists():
        return json.loads(part.read_text("utf8"))
    messages = "\n".join(f"{i}. {json.dumps(row['message'], ensure_ascii=False)}" for i, row in enumerate(rows, 1))
    prompt = PROMPT.format(hit=KINDS["HIT"], quiet=KINDS["QUIET"], messages=messages)
    for _ in range(3):
        labels = ask_json(provider, judge, prompt, temperature=0, **OPTIONS.get(judge, {})).get("labels", {})
        found = {row["case_id"]: labels.get(str(i)) for i, row in enumerate(rows, 1)}
        if all(label in KINDS for label in found.values()):
            part.write_text(json.dumps(found), "utf8")
            return found
    raise RuntimeError(f"{judge} did not label every message")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=[name for name in WRITERS if name.startswith("blind")], required=True)
    name = parser.parse_args().set
    rows = [json.loads(line) for line in (FOLDER / f"{name}.jsonl").read_text("utf8").splitlines()]
    judges = {model: provider for provider, model, _ in WRITERS[name]}
    parts = FOLDER / f"{name}.labels.parts"
    parts.mkdir(exist_ok=True)
    jobs = []
    for judge, provider in judges.items():
        others = [row for row in rows if row["writer"] != judge]
        jobs += [(parts, provider, judge, others[i:i + PER_CALL]) for i in range(0, len(others), PER_CALL)]
    with ThreadPoolExecutor(2) as pool:
        second = {case: label for labels in pool.map(_label, jobs) for case, label in labels.items()}
    agree = sum(second[row["case_id"]] == row["label"] for row in rows)
    result = {
        "cases": len(rows),
        "agree": agree,
        "written_as_HIT_read_as_QUIET": sum(row["label"] == "HIT" and second[row["case_id"]] == "QUIET" for row in rows),
        "written_as_QUIET_read_as_HIT": sum(row["label"] == "QUIET" and second[row["case_id"]] == "HIT" for row in rows),
        "clinical_review": "NONE",
        "usage": usage_report(),
        "second_label": dict(sorted(second.items())),
    }
    (FOLDER / f"{name}.labels.json").write_text(json.dumps(result, indent=1) + "\n", "utf8", newline="\n")
    for part in parts.iterdir():
        part.unlink()
    parts.rmdir()
    print(json.dumps({key: value for key, value in result.items() if key != "second_label"}, indent=1))


if __name__ == "__main__":
    main()
