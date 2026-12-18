"""Release gate for the simple_agent corpus: which criteria may support an ESI
proposal, and which exact snapshot a proposal was made against.

Why this exists (roadmap P0, 05/12/2026): the SQL bundle mixes 1,711
``CLINICAL_AUTHORITY`` atoms with 57 ``MOCK_SIMULATION_ONLY`` atoms authored
from ``doc:internal_knowledge_mock`` -- and every one of those 57 carries an
``ASSIGN_ESI`` effect (ESI 1 to 5). Nothing on the matching path read
``authority_scope``, so a synthetic criterion could become the citation behind
a real patient's proposal. The loader now filters by an explicit policy before
the ``Corpus`` is built, so excluded atoms are neither retrieved, nor asked
about, nor matched, nor cited.

The release fingerprint is a SHA-256 over the canonical JSON of every record
the runtime actually uses (after the policy filter), each followed by its own
embedding vector. Two environments with the same fingerprint run the same
criteria; a proposal stamped with it can be traced back to the exact snapshot.

Algorithm v2 (plan §3.2, 17/12/2026): v1 sorted the records but hashed the
embedding matrices in load order, so the same snapshot read back in another
row order -- a Postgres ``SELECT`` without ``ORDER BY`` -- got another
fingerprint. v2 hashes every ``(id, vector)`` pair in ID order, as
little-endian float32 with its dimension, under a versioned algorithm name.
The v1 fingerprint of the snapshot as loaded is still computed and kept as
``legacy_release_id``/``legacy_checksum``, so a proposal stamped before v2
still resolves to its release (``CorpusRelease.names``).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np

#: The only scope approved to support a patient-facing ESI proposal.
CLINICAL_AUTHORITY = "CLINICAL_AUTHORITY"
DEFAULT_ALLOWED_AUTHORITY_SCOPES: tuple[str, ...] = (CLINICAL_AUTHORITY,)
#: Hashed into every v2 checksum: a change of algorithm can never collide.
CHECKSUM_ALGORITHM = "simple-corpus-checksum/v2"
#: Vectors are hashed in one byte order and width, whatever the host.
_VECTOR_DTYPE = np.dtype("<f4")
#: Which record list each embedding matrix is row-aligned with.
_EMBEDDED_RECORDS = (("concepts", "concept_id"), ("protocol_atoms", "atom_id"), ("fact_targets", "fact_target_id"))


class CorpusReleaseError(RuntimeError):
    """The corpus cannot be released under the configured policy."""


@dataclass(frozen=True)
class CorpusRelease:
    """What the runtime loaded, under which policy, and its fingerprint."""

    release_id: str
    checksum: str
    allowed_authority_scopes: tuple[str, ...]
    counts: dict[str, int]
    excluded_atoms_by_scope: dict[str, int]
    loaded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    checksum_algorithm: str = CHECKSUM_ALGORITHM
    #: The v1 fingerprint of the same snapshot as it was loaded.
    legacy_release_id: str | None = None
    legacy_checksum: str | None = None

    @property
    def includes_non_clinical_criteria(self) -> bool:
        return any(scope != CLINICAL_AUTHORITY for scope in self.allowed_authority_scopes)

    def names(self, release_id: str | None) -> bool:
        """Whether a persisted stamp refers to this snapshot, under v2 or v1."""
        return bool(release_id) and release_id in (self.release_id, self.legacy_release_id)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["allowed_authority_scopes"] = list(self.allowed_authority_scopes)
        data["includes_non_clinical_criteria"] = self.includes_non_clinical_criteria
        return data

    def stamp(self) -> dict[str, str]:
        """The compact reference written next to every persisted proposal."""
        return {"release_id": self.release_id, "checksum": self.checksum}


def parse_allowed_scopes(raw: str | Iterable[str] | None) -> tuple[str, ...]:
    """Normalise a comma-separated setting into a sorted, non-empty tuple."""
    if raw is None:
        return DEFAULT_ALLOWED_AUTHORITY_SCOPES
    tokens = raw.split(",") if isinstance(raw, str) else list(raw)
    scopes = tuple(sorted({token.strip().upper() for token in tokens if token and token.strip()}))
    return scopes or DEFAULT_ALLOWED_AUTHORITY_SCOPES


def filter_atom_rows(atom_rows: Sequence[Any], allowed_scopes: tuple[str, ...]) -> tuple[list[Any], dict[str, int]]:
    """Keep only atoms whose ``authority_scope`` is allowed; count the rest."""
    allowed = set(allowed_scopes)
    kept: list[Any] = []
    excluded: Counter[str] = Counter()
    for row in atom_rows:
        scope = (getattr(row, "authority_scope", None) or "UNSPECIFIED").upper()
        if scope in allowed:
            kept.append(row)
        else:
            excluded[scope] += 1
    if not kept:
        raise CorpusReleaseError(
            "No protocol atom matches the allowed authority scopes "
            f"{list(allowed_scopes)} -- refusing to start a runtime that could never cite a valid criterion."
        )
    return kept, dict(sorted(excluded.items()))


def _canonical(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return None  # embeddings are hashed as raw bytes separately
    return value


def _record_json(record: dict[str, Any]) -> bytes:
    return json.dumps(
        {key: _canonical(value) for key, value in record.items()}, sort_keys=True, ensure_ascii=False, default=str
    ).encode()


def _legacy_checksum(
    allowed_scopes: tuple[str, ...], record_sets: dict[str, Sequence[dict[str, Any]]], embeddings: Sequence[np.ndarray]
) -> str:
    """v1, kept only to resolve stamps written before v2: load-order embeddings."""
    digest = hashlib.sha256()
    digest.update(json.dumps(list(allowed_scopes)).encode())
    for name, key in (("concepts", "concept_id"), ("relations", None), ("protocol_atoms", "atom_id"), ("fact_targets", "fact_target_id")):
        records = record_sets[name]
        ordered = (
            sorted(records, key=lambda record: str(record.get(key)))
            if key
            else sorted(records, key=lambda record: json.dumps(record, sort_keys=True, default=str))
        )
        digest.update(name.encode())
        for record in ordered:
            digest.update(_record_json(record))
    for matrix in embeddings:
        digest.update(np.ascontiguousarray(matrix, dtype=np.float32).tobytes())
    return digest.hexdigest()


def _checksum(
    allowed_scopes: tuple[str, ...],
    record_sets: dict[str, Sequence[dict[str, Any]]],
    vectors: dict[str, np.ndarray],
) -> str:
    digest = hashlib.sha256()
    digest.update(CHECKSUM_ALGORITHM.encode())
    digest.update(json.dumps(list(allowed_scopes)).encode())
    digest.update(b"relations")
    for line in sorted(_record_json(record) for record in record_sets["relations"]):
        digest.update(line)
    for name, key in _EMBEDDED_RECORDS:
        matrix = vectors[name]
        digest.update(f"{name}:dim={matrix.shape[1]}".encode())
        pairs = sorted(
            ((str(record.get(key)), _record_json(record), row) for row, record in enumerate(record_sets[name])),
            key=lambda pair: (pair[0], pair[1]),
        )
        for record_id, line, row in pairs:
            digest.update(record_id.encode())
            digest.update(line)
            digest.update(matrix[row].tobytes())
    return digest.hexdigest()


def compute_release(
    *,
    concepts: Sequence[dict[str, Any]],
    relations: Sequence[dict[str, Any]],
    protocol_atoms: Sequence[dict[str, Any]],
    fact_targets: Sequence[dict[str, Any]],
    embeddings: Sequence[np.ndarray],
    allowed_scopes: tuple[str, ...],
    excluded_atoms_by_scope: dict[str, int],
) -> CorpusRelease:
    """Fingerprint the released snapshot.

    ``embeddings`` are the concept, protocol-atom and fact-target matrices,
    each row-aligned with its record list -- the order ``pg_corpus`` builds
    them in. A matrix whose rows do not match its records is refused rather
    than hashed into a fingerprint of a snapshot that never existed.
    """
    record_sets: dict[str, Sequence[dict[str, Any]]] = {
        "concepts": concepts,
        "relations": relations,
        "protocol_atoms": protocol_atoms,
        "fact_targets": fact_targets,
    }
    if len(embeddings) != len(_EMBEDDED_RECORDS):
        raise CorpusReleaseError(
            f"expected {len(_EMBEDDED_RECORDS)} embedding matrices (concepts, protocol atoms, fact targets), "
            f"got {len(embeddings)}"
        )
    vectors: dict[str, np.ndarray] = {}
    for (name, _key), matrix in zip(_EMBEDDED_RECORDS, embeddings, strict=True):
        array = np.ascontiguousarray(matrix, dtype=_VECTOR_DTYPE)
        if array.ndim != 2 or array.shape[0] != len(record_sets[name]):
            raise CorpusReleaseError(
                f"{name}: {array.shape[0] if array.ndim else 0} embedding rows for {len(record_sets[name])} records"
            )
        vectors[name] = array

    checksum = _checksum(allowed_scopes, record_sets, vectors)
    legacy_checksum = _legacy_checksum(allowed_scopes, record_sets, embeddings)
    return CorpusRelease(
        release_id=f"simple-corpus-{checksum[:12]}",
        checksum=checksum,
        allowed_authority_scopes=allowed_scopes,
        counts={
            "clinical_concepts": len(concepts),
            "concept_relations": len(relations),
            "protocol_atoms": len(protocol_atoms),
            "fact_targets": len(fact_targets),
        },
        excluded_atoms_by_scope=excluded_atoms_by_scope,
        legacy_release_id=f"simple-corpus-{legacy_checksum[:12]}",
        legacy_checksum=legacy_checksum,
    )
