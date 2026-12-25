"""Does the agent's concept search find the concepts a message is labelled with?

    python -m eval.retrieval_concepts --out eval/results/retrieval_20261224.json

Openings of ``eval/generated_mock_v2`` are searched as the agent does before a
turn (the whole message) and as its model does (one short clause at a time).
Three rankings answer the same queries, each cut to the size the agent uses:

- ``cosine``   the embedding alone;
- ``added``    the ranking before rank fusion: exact aliases first, then cosine plus 0.2 x shared words;
- ``fused``    the agent's own search now (``AgentToolbox._rank_concepts``).

The fusion's settings were chosen on ``train``. The other splits were looked at
once, afterwards; the labels cover a whole conversation, so a message that has
not said everything yet cannot reach 100%. Embeds about 5,600 short texts (less
than 0.01 USD), takes about two minutes and needs the local reference database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from openai import OpenAI

from src.services.db import sync_engine
from src.simple_agent.corpus import Corpus, cosine_scores, fold
from src.simple_agent.fingerprint import EMBEDDING_MODEL
from src.simple_agent.pg_corpus import load_corpus_from_postgres
from src.simple_agent.session import Session
from src.simple_agent.tools import EMBEDDING_CANDIDATES, MIN_RELEVANT_SCORE, AgentToolbox

from .run import _git_sha

MOCK = Path("eval/generated_mock_v2")
SPLITS = ("train", "validation", "test", "needs_medical_review")
RETURNED = 12  # what search_clinical_concepts hands to the model at most
SMALL_TALK = (
    "hôm nay trời đẹp quá", "bạn đoán xem", "chào bạn nhé", "cảm ơn bạn nhiều", "bạn là ai vậy", "tôi không biết nữa",
    "bạn làm được gì", "mấy giờ rồi nhỉ", "cho mình hỏi chút với", "ừ đúng rồi", "không có gì đâu", "đợi mình xíu",
    "app này dùng sao", "tên bạn là gì", "tối nay ăn gì ngon", "mình đang ở hà nội", "con mình tên bi", "mai mình đi làm",
    "phòng khám mở cửa mấy giờ", "đặt lịch khám như nào", "giá khám bao nhiêu", "đội tuyển đá hay thật",
)


def cosine_only(corpus: Corpus, _query: str, vector: np.ndarray) -> list[str]:
    scores = cosine_scores(vector, corpus.concept_embeddings)
    order = np.argsort(scores)[::-1][:EMBEDDING_CANDIDATES]
    return [corpus.concept_metadata[row]["concept_id"] for row in order if scores[row] >= MIN_RELEVANT_SCORE]


def added(corpus: Corpus, query: str, vector: np.ndarray) -> list[str]:
    """The ranking the agent used before: words were split at spaces only, so "đau ngực," was not "đau ngực"."""

    def tokens(text: str) -> set[str]:
        return {word for word in fold(text).split(" ") if len(word) >= 2} & known

    known = corpus.concept_words  # type: ignore[attr-defined]
    folded = f" {fold(query)} "
    exact = list(dict.fromkeys(cid for alias, cid in corpus.spaced_aliases if f" {alias} " in folded))  # type: ignore[attr-defined]
    scores = cosine_scores(vector, corpus.concept_embeddings)
    said = tokens(query)
    pool = [
        (float(scores[row]) + 0.2 * len(said & corpus.concept_tokens[cid]) / max(len(said), 1), cid)
        for row in np.argsort(scores)[::-1][:30]
        if scores[row] >= MIN_RELEVANT_SCORE and (cid := corpus.concept_metadata[row]["concept_id"])
    ]
    best = [cid for _, cid in sorted(pool, key=lambda item: -item[0])][:EMBEDDING_CANDIDATES]
    return exact + [cid for cid in best if cid not in exact]


def fused(corpus: Corpus, query: str, vector: np.ndarray) -> list[str]:
    return [item["concept_id"] for item in AgentToolbox(corpus, Session(), lambda _text: vector)._rank_concepts(query)]


ARMS: dict[str, Callable[[Corpus, str, np.ndarray], list[str]]] = {"cosine": cosine_only, "added": added, "fused": fused}


def embed(texts: list[str]) -> np.ndarray:
    client = OpenAI()
    rows: list[list[float]] = []
    for start in range(0, len(texts), 500):
        reply = client.embeddings.create(model=EMBEDDING_MODEL, input=texts[start:start + 500])
        rows += [item.embedding for item in reply.data]
    return np.array(rows, dtype=np.float32)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus = load_corpus_from_postgres(sync_engine)
    labels = {c["concept_id"]: [c["canonical_name"], *c.get("aliases", [])] for c in corpus.concepts}
    corpus.concept_words = {word for tokens in corpus.concept_tokens.values() for word in tokens}  # type: ignore[attr-defined]
    corpus.spaced_aliases = sorted(  # type: ignore[attr-defined]
        {(fold(label), cid) for cid, names in labels.items() for label in names if fold(label)},
        key=lambda item: len(item[0]), reverse=True,
    )

    cases, inputs = [], {}
    for split in SPLITS:
        path = MOCK / f"{split}.jsonl"
        inputs[path.as_posix()] = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for line in path.read_text("utf8").splitlines():
            case = json.loads(line)
            wanted = set(case["expected_state"]["concept_ids"])
            message = case["presentation"]["initial_message"]
            clauses = [part.strip() for part in re.split(r"[.,;!?\n]+", message) if len(part.split()) >= 2]
            if wanted:
                cases.append((split, message, clauses, wanted))
    texts = [text for _, message, clauses, _ in cases for text in (message, *clauses)] + list(SMALL_TALK)
    vector_of = dict(zip(texts, embed(texts), strict=True))

    report: dict[str, dict] = {}
    seconds: list[float] = []
    for name, rank in ARMS.items():
        answers = {}
        for text in dict.fromkeys(texts):
            started = time.perf_counter()
            answers[text] = rank(corpus, text, vector_of[text])[:RETURNED]
            if name == "fused":
                seconds.append(time.perf_counter() - started)
        report[name] = {"small_talk_candidates": sum(len(answers[text]) for text in SMALL_TALK)}
        for group, splits in (("train", ("train",)), ("held_out", SPLITS[1:]), ("test", ("test",))):
            rows = [case for case in cases if case[0] in splits]
            wanted_total = sum(len(wanted) for *_, wanted in rows)
            first = [next((i for i, cid in enumerate(answers[m], 1) if cid in wanted), 0) for _, m, _, wanted in rows]
            by_clause = [set().union(*(answers[clause] for clause in clauses), set()) for _, _, clauses, _ in rows]
            report[name][group] = {
                "cases": len(rows),
                "labelled_concepts": wanted_total,
                "recall": round(sum(len(wanted & set(answers[m])) for _, m, _, wanted in rows) / wanted_total, 4),
                "recall_top_4": round(sum(len(wanted & set(answers[m][:4])) for _, m, _, wanted in rows) / wanted_total, 4),
                "mrr": round(sum(1 / rank for rank in first if rank) / len(rows), 4),
                "candidates_per_message": round(sum(len(answers[m]) for _, m, _, _ in rows) / len(rows), 1),
                "recall_clause_by_clause": round(
                    sum(len(case[3] & found) for case, found in zip(rows, by_clause, strict=True)) / wanted_total, 4
                ),
                "candidates_clause_by_clause": round(sum(map(len, by_clause)) / len(rows), 1),
            }
    seconds.sort()
    result = {
        "scored_at": datetime.now(UTC).isoformat(),
        "commit": _git_sha(),
        "corpus_release": corpus.release.as_dict(),
        "embedding_model": EMBEDDING_MODEL,
        "inputs": inputs,
        "arms": report,
        "fused_search_ms": {
            "queries": len(seconds),
            "median": round(seconds[len(seconds) // 2] * 1000, 2),
            "p95": round(seconds[int(len(seconds) * 0.95)] * 1000, 2),
            "note": "without the embedding call",
        },
        "clinical_review": "NONE",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf8", newline="\n")
    print(json.dumps({key: result[key] for key in ("arms", "fused_search_ms")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
