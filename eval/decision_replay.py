"""Replay the decision step on the labelled facts of ``eval/generated_mock_v2`` and time its parts.

    python -m eval.decision_replay --out eval/results/decision_20261224.json

A case's label was computed from the same 1,711 criteria by a second,
independent implementation (``golden_validator.satisfied_esi``). A match says
the engine applies the criteria correctly to facts that are already
structured. It does not say the criteria are clinically right, nor that the
interview gets those facts out of a patient.

- ``patient_report``  the facts a patient can give, nothing else;
- ``with_count``      the same, and where the case waits for the resource count
  only, a nurse enters the labelled one (``decide_with_staff_count``);
- ``searched_only``   the rule before ADR-0005: only the criteria a search had
  found, plus the general ones. The search passages were written once by the
  agent's own model from the labelled state (``eval/decision_queries.json``).

Every proposal goes through the production proof check. Needs the local
reference database and an embedding key (less than 0.01 USD).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from openai import OpenAI
from sqlalchemy import text as sql_text

from src.services.db import sync_engine
from src.services.simple_decision_record import VERIFIED, conclude, conclude_with_staff_count
from src.simple_agent import prompts
from src.simple_agent.corpus import Corpus
from src.simple_agent.decision import (
    ATOM_RETRIEVAL_LIMIT,
    RESOURCE_COUNT_FACT_ID,
    awaits_staff_count,
    criteria_by_level,
    criteria_in_play,
    decision_facts,
    evaluate_atoms,
    evaluate_case,
    remember_deciding,
    retrieve_atoms_scored,
)
from src.simple_agent.fingerprint import DECISION_POLICY_VERSION, EMBEDDING_MODEL, understanding_model
from src.simple_agent.pg_corpus import load_corpus_from_postgres
from src.simple_agent.session import Session

from .run import _git_sha

MOCK = Path("eval/generated_mock_v2")
SPLITS = ("train", "validation", "test", "needs_medical_review")
QUERIES = Path("eval/decision_queries.json")


def write_queries(corpus: Corpus, cases: list[dict[str, Any]]) -> dict[str, str]:
    """The English passage each case is searched with, by the agent's model under its own instructions."""
    system = next(value for value in vars(prompts).values() if isinstance(value, str) and "Retrieval query:" in value)
    rule = system[system.index("Retrieval query:"):system.index("Ending the turn:")]
    client = OpenAI(max_retries=5)

    def ask(case: dict[str, Any]) -> str:
        state = case["expected_state"]
        known = {
            "patient_concepts": [
                corpus.concept_by_id[cid]["canonical_name"] for cid in state["concept_ids"] if cid in corpus.concept_by_id
            ],
            "known_facts": {
                corpus.fact_by_id[fid]["name"]: value for fid, value in state["facts"].items() if fid in corpus.fact_by_id
            },
            "message": case["presentation"]["initial_message"],
        }
        reply = client.chat.completions.create(
            model=understanding_model(), temperature=0, response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": rule + '\nReturn JSON: {"retrieval_query": "..."}'},
                {"role": "user", "content": json.dumps(known, ensure_ascii=False)},
            ],
        )
        return json.loads(reply.choices[0].message.content or "{}")["retrieval_query"]

    with ThreadPoolExecutor(16) as pool:
        return dict(zip((case["case_id"] for case in cases), pool.map(ask, cases), strict=True))


def embed(texts: list[str]) -> np.ndarray:
    client = OpenAI()
    rows: list[list[float]] = []
    for start in range(0, len(texts), 500):
        reply = client.embeddings.create(model=EMBEDDING_MODEL, input=texts[start:start + 500])
        rows += [item.embedding for item in reply.data]
    return np.array(rows, dtype=np.float32)


def percentiles(seconds: list[float]) -> dict[str, float]:
    ordered = sorted(seconds)
    return {
        "runs": len(ordered),
        "median_ms": round(ordered[len(ordered) // 2] * 1000, 2),
        "p95_ms": round(ordered[int(len(ordered) * 0.95)] * 1000, 2),
        "max_ms": round(ordered[-1] * 1000, 2),
    }


def compare_with_label(rows: list[dict[str, Any]], arm: str, splits: tuple[str, ...]) -> dict[str, Any]:
    chosen = [row for row in rows if row["split"] in splits and row["label"] is not None]
    results = Counter(
        "no_proposal" if row[arm] is None else "match" if row[arm] == row["label"]
        else "more_urgent_than_label" if row[arm] < row["label"] else "less_urgent_than_label"
        for row in chosen
    )
    return {"cases": len(chosen), **dict(sorted(results.items())), "match_rate": round(results["match"] / len(chosen), 4)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus = load_corpus_from_postgres(sync_engine)
    cases, inputs = [], {}
    for split in SPLITS:
        path = MOCK / f"{split}.jsonl"
        inputs[path.as_posix()] = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        cases += [{**json.loads(line), "split": split} for line in path.read_text("utf8").splitlines()]
    labelled = [case for case in cases if case["expected_decision"].get("esi")]

    queries: dict[str, str] = json.loads(QUERIES.read_text("utf8")) if QUERIES.exists() else {}
    if missing := [case for case in labelled if case["case_id"] not in queries]:
        queries |= write_queries(corpus, missing)
        QUERIES.write_text(json.dumps(dict(sorted(queries.items())), ensure_ascii=False, indent=0) + "\n", "utf8", newline="\n")
    vectors = dict(zip(queries, embed(list(queries.values())), strict=True))

    took: dict[str, list[float]] = {}

    def timed(name: str, work: Callable[[], Any]) -> Any:
        started = time.perf_counter()
        answer = work()
        took.setdefault(name, []).append(time.perf_counter() - started)
        return answer

    def level_of(supported: list[dict[str, Any]]) -> int | None:
        return min(criteria_by_level(supported), default=None)

    def concluded(session: Session, level: int | None, case_id: str) -> bool:
        """Whether the production check accepts the proposal; also what builds the handoff."""
        remember_deciding(session, evaluate_case(corpus, session)[0])
        result = {"decision": {
            "action": "RETURN_MATCH" if level else "RETURN_INCOMPLETE",
            "matched_esi_levels": [level] if level else [], "status_v2": "PROPOSED" if level else "INSUFFICIENT_EVIDENCE",
        }}
        conclusion = timed("proof_and_sbar", lambda: conclude(
            result=result, engine_session=session, corpus=corpus, session_id=case_id
        ))
        return conclusion is not None and conclusion.verification_status == VERIFIED

    # A first pass warms caches and is not timed.
    for case in cases[:40]:
        evaluate_case(corpus, Session(facts=dict(case["expected_state"]["facts"])))

    rows = []
    same_top = 0
    with sync_engine.connect() as database:
        nearest = sql_text(
            "SELECT atom_id FROM simple_agent_protocol_atoms WHERE authority_scope = 'CLINICAL_AUTHORITY' "
            "ORDER BY embedding <=> CAST(:vector AS vector) LIMIT :limit"
        )
        for case in cases:
            state, case_id = case["expected_state"], case["case_id"]
            session = Session(facts=dict(state["facts"]))
            supported, _missing, _excluded = timed("match_criteria", lambda s=session: evaluate_case(corpus, s))
            level = level_of(supported)
            row = {
                "case_id": case_id, "split": case["split"], "label": case["expected_decision"].get("esi"),
                "patient_report": level, "verified": concluded(session, level, case_id) if level else None,
            }
            count = state["clinician_only_facts"].get(RESOURCE_COUNT_FACT_ID)
            waiting = Session(facts=dict(state["facts"]))
            if count is not None and awaits_staff_count(corpus, waiting):
                conclusion = timed("decide_with_count", lambda s=waiting, n=count, c=case_id: conclude_with_staff_count(
                    engine_session=s, corpus=corpus, session_id=c, resource_count=n
                ))
                row["with_count"] = conclusion.proof.proposed_esi
                row["verified_with_count"] = conclusion.verification_status == VERIFIED
            else:
                row["with_count"] = level
            if case_id in vectors:
                vector = vectors[case_id]
                found = timed("search_criteria", lambda v=vector: retrieve_atoms_scored(corpus, lambda _q: v, ""))
                rows_db = timed("pgvector_query", lambda v=vector: database.execute(
                    nearest, {"vector": str(v.tolist()), "limit": ATOM_RETRIEVAL_LIMIT}
                ).scalars().all())
                same_top += {atom["atom_id"] for atom, _ in found} <= set(rows_db)
                gated = Session(facts=dict(state["facts"]), seen_atom_ids=[atom["atom_id"] for atom, _ in found])
                facts = decision_facts(gated, corpus)
                row["searched_only"] = level_of(evaluate_atoms(criteria_in_play(corpus, gated), facts)[0])
            rows.append(row)

    unlabelled = [row for row in rows if row["label"] is None]
    proposals = [row for row in rows if row["patient_report"] is not None]
    by_count = [row for row in rows if "verified_with_count" in row]
    result = {
        "scored_at": datetime.now(UTC).isoformat(),
        "commit": _git_sha(),
        "policy_version": DECISION_POLICY_VERSION,
        "corpus_release": corpus.release.as_dict(),
        "inputs": inputs,
        "arms": {
            arm: {"all": compare_with_label(rows, arm, SPLITS)}
            | {split: compare_with_label(rows, arm, (split,)) for split in SPLITS}
            for arm in ("searched_only", "patient_report", "with_count")
        },
        "cases_without_a_label": {"cases": len(unlabelled), "proposals": sum(r["patient_report"] is not None for r in unlabelled)},
        "proofs": {
            "proposals": len(proposals), "verified": sum(bool(row["verified"]) for row in proposals),
            "after_a_count": len(by_count), "verified_after_a_count": sum(row["verified_with_count"] for row in by_count),
        },
        "time": {name: percentiles(seconds) for name, seconds in sorted(took.items())},
        "pgvector_top_8_holds_the_agents_top_8": f"{same_top}/{len(vectors)}",
        "machine": f"{platform.platform()}, {platform.processor()}",
        "clinical_review": "NONE",
        "cases_detail": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf8", newline="\n")
    print(json.dumps({key: value for key, value in result.items() if key != "cases_detail"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
