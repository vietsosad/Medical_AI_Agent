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
the runtime actually uses (after the policy filter) plus the raw embedding
bytes. Two environments with the same fingerprint run the same criteria; a
proposal stamped with it can be traced back to the exact snapshot.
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

    @property
    def includes_non_clinical_criteria(self) -> bool:
        return any(scope != CLINICAL_AUTHORITY for scope in self.allowed_authority_scopes)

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
    digest = hashlib.sha256()
    digest.update(json.dumps(list(allowed_scopes)).encode())
    for name, records, key in (
        ("concepts", concepts, "concept_id"),
        ("relations", relations, None),
        ("protocol_atoms", protocol_atoms, "atom_id"),
        ("fact_targets", fact_targets, "fact_target_id"),
    ):
        ordered = (
            sorted(records, key=lambda record: str(record.get(key)))
            if key
            else sorted(records, key=lambda record: json.dumps(record, sort_keys=True, default=str))
        )
        digest.update(name.encode())
        for record in ordered:
            digest.update(
                json.dumps({k: _canonical(v) for k, v in record.items()}, sort_keys=True, ensure_ascii=False, default=str).encode()
            )
    for matrix in embeddings:
        digest.update(np.ascontiguousarray(matrix, dtype=np.float32).tobytes())
    checksum = digest.hexdigest()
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
    )
