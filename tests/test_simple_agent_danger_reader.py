"""The second reading for danger (src/simple_agent/danger_reader.py, ADR-0004).

The model is a stub: these tests hold what it answers to the contract -- it can
only raise a sign from our list, with words that are really in the message, and
whatever goes wrong is "unavailable", never "nothing seen".
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any

import pytest

from src.agents.simple_agent_runtime import runtime as runtime_module
from src.agents.simple_agent_runtime.runtime import SimpleAgentRuntime
from src.simple_agent.danger_reader import (
    NOT_RUN,
    NOTHING_SEEN,
    SIGN_FOUND,
    UNAVAILABLE,
    DangerReading,
    read_for_danger,
)
from src.simple_agent.everyday_signs import EVERYDAY_SIGNS
from src.simple_agent.prompts import DANGER_READER_SYSTEM_PROMPT, DANGER_SIGNS

MESSAGE = "Mẹ em 70 tuổi, từ trưa tới giờ rớt đũa hoài, hỏi gì cũng cười trừ. Tối qua vẫn khỏe."


class _Model:
    """Stands in for the OpenAI client; answers with ``answer`` or raises it."""

    def __init__(self, answer: Any) -> None:
        self._answer = answer
        self.sent: list[dict[str, Any]] = []
        self.options: dict[str, Any] = {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def with_options(self, **options: Any) -> _Model:
        self.options = options
        return self

    def _create(self, **request: Any) -> Any:
        self.sent.append(json.loads(request["messages"][-1]["content"]))
        if isinstance(self._answer, Exception):
            raise self._answer
        text = self._answer if isinstance(self._answer, str) else json.dumps(self._answer, ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def _read(answer: Any, message: str = MESSAGE, question: str | None = None) -> DangerReading:
    return read_for_danger(_Model(answer), message, question=question)


def test_a_danger_is_raised_with_our_label_and_the_patients_words() -> None:
    reading = _read(
        {"happening": "Đột quỵ, ESI 2", "danger": True, "sign": "WEAKNESS", "quote": "từ trưa tới giờ rớt đũa hoài"}
    )

    assert reading.status == SIGN_FOUND and reading.signal is not None
    assert reading.signal.rule_id == "SA_READER_WEAKNESS_V1"
    assert reading.signal.kind == "EMERGENCY"
    assert reading.signal.label == DANGER_SIGNS["WEAKNESS"][1]
    assert reading.signal.trigger == "từ trưa tới giờ rớt đũa hoài"
    # The model's own words, and any level it lets slip, go nowhere.
    assert "ESI" not in json.dumps(reading.signal.as_dict() | reading.as_dict(), ensure_ascii=False)


def test_self_harm_keeps_its_own_kind() -> None:
    reading = _read({"danger": True, "sign": "SELF_HARM", "quote": "chắc mọi người đỡ khổ"}, "Không có em chắc mọi người đỡ khổ.")
    assert reading.signal is not None and reading.signal.kind == "SELF_HARM"


@pytest.mark.parametrize(
    ("quote", "kept"),
    [
        ("tu trua toi gio rot dua hoai", "tu trua toi gio rot dua hoai"),  # accents and case do not matter
        ("rớt đũa hoài ... hỏi gì cũng cười trừ", "rớt đũa hoài … hỏi gì cũng cười trừ"),  # parts joined into one
        ("rớt đũa hoài, méo miệng bên trái", "rớt đũa hoài"),  # only what the message says is kept
    ],
)
def test_the_quote_is_held_against_the_message(quote: str, kept: str) -> None:
    reading = _read({"danger": True, "sign": "WEAKNESS", "quote": quote})
    assert reading.signal is not None and reading.signal.trigger == kept


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ({"danger": True, "sign": "WEAKNESS", "quote": "méo miệng, liệt nửa người"}, "QUOTE_NOT_IN_MESSAGE"),
        ({"danger": True, "sign": "WEAKNESS", "quote": None}, "QUOTE_NOT_IN_MESSAGE"),
        ({"danger": True, "sign": "STROKE", "quote": "rớt đũa hoài"}, "UNKNOWN_SIGN"),
        ({"danger": True, "quote": "rớt đũa hoài"}, "UNKNOWN_SIGN"),
        ({"danger": "yes"}, "MALFORMED"),
        ({}, "MALFORMED"),
        ("[]", "MALFORMED"),
        ("Không có gì nguy hiểm.", "MALFORMED"),
        (TimeoutError("slow"), "TimeoutError"),
        (RuntimeError("provider down"), "RuntimeError"),
    ],
)
def test_whatever_goes_wrong_is_unavailable_never_nothing_seen(answer: Any, problem: str) -> None:
    reading = _read(answer)
    assert (reading.status, reading.signal, reading.problem) == (UNAVAILABLE, None, problem)
    assert reading.as_dict() == {"status": UNAVAILABLE, "problem": problem}


def test_nothing_seen_is_stored_as_just_that() -> None:
    assert _read({"danger": False, "sign": None, "quote": None}).as_dict() == {"status": NOTHING_SEEN}


def test_the_model_gets_the_question_and_one_bounded_try() -> None:
    model = _Model({"danger": False})
    read_for_danger(model, MESSAGE, question="Mẹ bạn cầm nắm có bình thường không?", timeout=3)

    assert model.sent == [{"previous_question": "Mẹ bạn cầm nắm có bình thường không?", "message": MESSAGE}]
    assert model.options == {"timeout": 3, "max_retries": 0}


@pytest.mark.parametrize("answer", ["có ạ", "8 trên 10", "không rõ"])
def test_a_bare_answer_is_left_to_the_interview(answer: str) -> None:
    model = _Model({"danger": True, "sign": "OTHER", "quote": answer})
    assert read_for_danger(model, answer, question="Bạn có khó thở không?").status == NOT_RUN
    assert model.sent == []
    # The same words as an opening have no question to be read against.
    assert read_for_danger(model, answer).status != NOT_RUN and len(model.sent) == 1


def test_the_model_is_offered_every_sign_of_the_screen_and_one_catch_all() -> None:
    assert len(DANGER_SIGNS) == len(EVERYDAY_SIGNS) + 1 and "OTHER" in DANGER_SIGNS
    for key, (_, label) in DANGER_SIGNS.items():
        assert f"- {key}: {label}" in DANGER_READER_SYSTEM_PROMPT


# -- the runtime's side -----------------------------------------------------------


class _Agent:
    def __init__(self, *, sleep: float = 0.0, error: Exception | None = None) -> None:
        self.sessions: dict[str, Any] = {}
        self.decision_policy = {"allow_resource_estimate_for_esi": False}
        self._sleep, self._error = sleep, error
        self.calls = 0

    def read_danger(self, message: str, *, question: str | None, timeout: float) -> DangerReading:
        self.calls += 1
        time.sleep(self._sleep)
        if self._error is not None:
            raise self._error
        return DangerReading(NOTHING_SEEN)


def _settings(monkeypatch: pytest.MonkeyPatch, *, enabled: bool = True, limit: float = 5.0) -> None:
    settings = SimpleNamespace(
        simple_agent_danger_reader_enabled=enabled, simple_agent_danger_reader_timeout_seconds=limit
    )
    monkeypatch.setattr(runtime_module, "get_settings", lambda: settings)


@pytest.mark.asyncio
async def test_the_runtime_reports_a_reading_that_could_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings(monkeypatch)
    reading = await SimpleAgentRuntime(_Agent(error=RuntimeError("OPENAI_API_KEY is not set"))).read_danger("đau đầu")
    assert (reading.status, reading.problem) == (UNAVAILABLE, "RuntimeError")


@pytest.mark.asyncio
async def test_the_runtime_does_not_wait_for_a_reading_past_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings(monkeypatch, limit=-0.95)  # the runtime allows one second more than the call itself
    started = asyncio.get_running_loop().time()
    reading = await SimpleAgentRuntime(_Agent(sleep=0.6)).read_danger("đau đầu")
    assert (reading.status, reading.problem) == (UNAVAILABLE, "TimeoutError")
    assert asyncio.get_running_loop().time() - started < 0.5


@pytest.mark.asyncio
async def test_a_switched_off_reader_is_not_called_and_is_part_of_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings(monkeypatch, enabled=False)
    agent = _Agent()
    runtime = SimpleAgentRuntime(agent)

    assert (await runtime.read_danger("đau đầu")).status == NOT_RUN
    assert agent.calls == 0
    assert runtime.decision_policy == {"allow_resource_estimate_for_esi": False, "danger_reader": False}
