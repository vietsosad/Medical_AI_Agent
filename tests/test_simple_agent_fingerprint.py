"""The agent build fingerprint an evaluation run records (plan §8.1)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.simple_agent import fingerprint, prompts
from src.simple_agent.fingerprint import FINGERPRINT_KEYS, agent_fingerprint

RELEASE = SimpleNamespace(release_id="simple-corpus-0123456789ab")


def test_every_part_is_present_and_hashes_expose_no_text() -> None:
    parts = agent_fingerprint(RELEASE)

    assert tuple(parts) == FINGERPRINT_KEYS
    assert parts["index"] == RELEASE.release_id
    for key in FINGERPRINT_KEYS:
        if key.endswith("_sha256"):
            assert len(parts[key]) == 64 and set(parts[key]) <= set("0123456789abcdef")


def test_the_fingerprint_is_stable_for_one_build() -> None:
    assert agent_fingerprint(RELEASE) == agent_fingerprint(RELEASE)


def test_a_prompt_edit_changes_only_the_prompt_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    before = agent_fingerprint(RELEASE)
    monkeypatch.setattr(prompts, "UNDERSTANDING_SYSTEM_PROMPT", prompts.UNDERSTANDING_SYSTEM_PROMPT + " ")

    after = agent_fingerprint(RELEASE)

    assert after["prompt_sha256"] != before["prompt_sha256"]
    assert {key: value for key, value in after.items() if key != "prompt_sha256"} == {
        key: value for key, value in before.items() if key != "prompt_sha256"
    }


def test_the_model_comes_from_the_setting_every_phase_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_TRIAGE_MODEL", "some-other-model")

    assert agent_fingerprint(RELEASE)["model"] == "some-other-model"
    monkeypatch.delenv("DEEP_TRIAGE_MODEL")
    assert agent_fingerprint(RELEASE)["model"] == fingerprint.DEFAULT_UNDERSTANDING_MODEL


def test_the_estimate_policy_changes_only_the_policy_hash() -> None:
    strict = agent_fingerprint(RELEASE, policy={"allow_resource_estimate_for_esi": False})
    simulation = agent_fingerprint(RELEASE, policy={"allow_resource_estimate_for_esi": True})

    assert {key for key in FINGERPRINT_KEYS if strict[key] != simulation[key]} == {"policy_sha256"}


def test_an_unreleased_corpus_is_named_as_such() -> None:
    assert agent_fingerprint(None)["index"] == "unreleased"
