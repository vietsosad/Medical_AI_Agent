"""Corpus release gate and runtime turn bounds (roadmap P0, 05/12/2026)."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from src.agents.simple_agent_runtime import SimpleAgentRuntime, SimpleAgentTurnTimeoutError
from src.simple_agent.corpus_release import (
    CLINICAL_AUTHORITY,
    CorpusReleaseError,
    filter_atom_rows,
    parse_allowed_scopes,
)
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle


@pytest.fixture(scope="module")
def released():
    return load_corpus_from_sql_bundle()


def test_the_default_release_admits_only_clinical_authority_criteria(released) -> None:
    scopes = {atom["authority_scope"] for atom in released.protocol_atoms}

    assert scopes == {CLINICAL_AUTHORITY}
    assert released.release.excluded_atoms_by_scope == {"MOCK_SIMULATION_ONLY": 57}
    assert released.release.counts["protocol_atoms"] == 1711
    assert released.release.includes_non_clinical_criteria is False
    # Excluded atoms cannot be retrieved either: the embedding index matches.
    assert len(released.protocol_embeddings) == len(released.protocol_atoms)
    assert not any(atom_id.startswith("atom:") and atom_id not in released.atom_by_id
                   for atom_id in released.generic_fallback_atom_ids)


def test_mock_criteria_are_a_visible_opt_in_with_a_different_fingerprint(released) -> None:
    simulation = load_corpus_from_sql_bundle(allowed_scopes=("CLINICAL_AUTHORITY", "MOCK_SIMULATION_ONLY"))

    assert len(simulation.protocol_atoms) == 1768
    assert simulation.release.includes_non_clinical_criteria is True
    assert simulation.release.excluded_atoms_by_scope == {}
    assert simulation.release.checksum != released.release.checksum


def test_the_release_fingerprint_is_reproducible(released) -> None:
    again = load_corpus_from_sql_bundle()

    assert again.release.checksum == released.release.checksum
    assert again.release.release_id == f"simple-corpus-{released.release.checksum[:12]}"
    assert released.release.stamp() == {"release_id": released.release.release_id, "checksum": released.release.checksum}


def test_a_policy_that_admits_nothing_refuses_to_start() -> None:
    rows = [SimpleNamespace(authority_scope="MOCK_SIMULATION_ONLY")]

    with pytest.raises(CorpusReleaseError):
        filter_atom_rows(rows, ("CLINICAL_AUTHORITY",))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, ("CLINICAL_AUTHORITY",)),
        ("", ("CLINICAL_AUTHORITY",)),
        (" clinical_authority , mock_simulation_only ", ("CLINICAL_AUTHORITY", "MOCK_SIMULATION_ONLY")),
    ],
)
def test_allowed_scopes_are_normalised(raw: str | None, expected: tuple[str, ...]) -> None:
    assert parse_allowed_scopes(raw) == expected


# -- runtime bounds ------------------------------------------------------------


class _StubAgent:
    def __init__(self, *, sleep: float = 0.0, error: Exception | None = None) -> None:
        self.sessions: dict[str, Session] = {}
        self.corpus = SimpleNamespace(release=None)
        self._sleep = sleep
        self._error = error

    def process_turn(self, session_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.setdefault(session_id, Session())
        session.remember_turn("patient", message)
        if self._sleep:
            time.sleep(self._sleep)
        if self._error:
            raise self._error
        return {"message": "ok", "decision": {"route": "TRIAGE", "action": "ASK_NEXT"}}


@pytest.mark.asyncio
async def test_a_turn_over_the_limit_times_out_and_drops_the_half_applied_session() -> None:
    runtime = SimpleAgentRuntime(_StubAgent(sleep=0.5))

    with pytest.raises(SimpleAgentTurnTimeoutError):
        await runtime.process_turn("s-1", "đau ngực", restore=Session(), timeout_seconds=0.05)

    assert runtime.has_hot_session("s-1") is False


@pytest.mark.asyncio
async def test_a_failed_turn_drops_the_hot_session_so_the_next_turn_restores_from_postgres() -> None:
    runtime = SimpleAgentRuntime(_StubAgent(error=RuntimeError("provider down")))

    with pytest.raises(RuntimeError):
        await runtime.process_turn("s-2", "ho", restore=Session(), timeout_seconds=5)

    assert runtime.has_hot_session("s-2") is False


@pytest.mark.asyncio
async def test_a_turn_within_the_limit_keeps_its_hot_session() -> None:
    runtime = SimpleAgentRuntime(_StubAgent())

    result = await runtime.process_turn("s-3", "ho", restore=Session(), timeout_seconds=5)

    assert result["message"] == "ok"
    assert runtime.has_hot_session("s-3") is True
