"""The Postgres corpus loader reads vectors as text and parses them to float32.

Through the ORM each 1536-dim vector arrived as a Python list of floats, and
loading the corpus that way alone pushed a 512 MB instance past its memory at
startup. Parsing pgvector's text form must still give the same corpus: the
release checksum, which hashes every vector, is the proof.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from src.simple_agent.pg_corpus import corpus_from_rows, parse_vector
from src.simple_agent.sql_bundle_corpus import DEFAULT_SQL_BUNDLE, _bundle_rows


def _as_pgvector_text(values: object) -> str:
    return "[" + ",".join(str(float(value)) for value in values) + "]"


def test_a_vector_is_parsed_to_float32() -> None:
    parsed = parse_vector("[0.5,-1.25,3e-05]")

    assert parsed is not None and parsed.dtype == np.float32
    assert parsed.tolist() == np.array([0.5, -1.25, 3e-05], dtype=np.float32).tolist()


def test_a_missing_vector_stays_missing() -> None:
    assert parse_vector(None) is None


def test_vectors_read_as_text_give_the_same_release() -> None:
    rows = _bundle_rows(DEFAULT_SQL_BUNDLE.resolve())
    as_listed = corpus_from_rows(*rows)

    def through_text(table: list[SimpleNamespace]) -> list[SimpleNamespace]:
        if not table or not hasattr(table[0], "embedding"):
            return table
        return [
            SimpleNamespace(**{**vars(row), "embedding": parse_vector(_as_pgvector_text(row.embedding))})
            for row in table
        ]

    as_parsed = corpus_from_rows(*(through_text(table) for table in rows))

    assert as_parsed.release.checksum == as_listed.release.checksum
    assert as_parsed.release.release_id == as_listed.release.release_id
