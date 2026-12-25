"""A patient who has described the problem is not asked to describe it again."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from deepagents import create_deep_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from src.simple_agent import deepagent_understanding as dau
from src.simple_agent.agent import DESCRIBE_THE_PROBLEM, SimpleTriageAgent
from src.simple_agent.corpus import Corpus
from src.simple_agent.session import Session
from src.simple_agent.sql_bundle_corpus import load_corpus_from_sql_bundle
from src.simple_agent.tools import NO_COMPLAINT_RECORDED, AgentToolbox

CHEST_PAIN = "concept:chest_pain"
MESSAGE = "Tôi 50 tuổi, huyết áp đo được 128/74, bị đau ngực từ sáng nay."


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus_from_sql_bundle()


def _zero(_text: str) -> np.ndarray:
    return np.zeros(1536, dtype=np.float32)


def _toolbox(corpus: Corpus, message: str = MESSAGE) -> AgentToolbox:
    session = Session()
    session.remember_turn("patient", message)
    return AgentToolbox(corpus, session, _zero)


# -- the model is asked once to record the complaint ------------------------------


def test_a_turn_without_a_complaint_is_sent_back_with_what_each_clause_resembles(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus)

    refused = toolbox.dispatch("finish_turn", {"intent": "TRIAGE"})

    assert refused["code"] == NO_COMPLAINT_RECORDED
    assert not toolbox.finished
    offered = {c["concept_id"]: item["patient_said"] for item in refused["candidates"] for c in item["concepts"]}
    assert offered[CHEST_PAIN] == "bị đau ngực từ sáng nay"
    # An id from this list needs no search of its own.
    assert toolbox.dispatch("record_concept", {"concept_id": CHEST_PAIN})["ok"]
    assert toolbox.dispatch("finish_turn", {"intent": "TRIAGE"}) == {"ok": True}


def test_the_model_may_still_find_no_complaint(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus)
    toolbox.dispatch("finish_turn", {"intent": "TRIAGE"})

    assert toolbox.dispatch("finish_turn", {"intent": "TRIAGE"}) == {"ok": True}
    assert toolbox.finished and not toolbox.session.concepts


@pytest.mark.parametrize(
    "ending",
    [
        {"intent": "TRIAGE", "clarification": "Bạn đau ở giữa ngực hay ở vùng dạ dày?"},
        {"intent": "TRIAGE", "patient_wants_to_stop": True},
        {"intent": "NON_CLINICAL", "conversational_response": "Chào bạn!"},
    ],
)
def test_an_ending_that_says_why_there_is_no_complaint_is_accepted(corpus: Corpus, ending: dict[str, Any]) -> None:
    assert _toolbox(corpus).dispatch("finish_turn", ending) == {"ok": True}


@pytest.mark.parametrize(
    "message",
    [
        # Short: asking what is wrong costs the patient nothing.
        "nếu tôi bị đau ngực thì sao nhỉ",
        # Long, and no clause resembles any concept.
        "app này nhìn cũng đẹp đấy, ai làm ra vậy, dùng có mất phí hay đăng ký gì không bạn",
    ],
)
def test_a_message_without_a_story_is_not_sent_back(corpus: Corpus, message: str) -> None:
    assert _toolbox(corpus, message).dispatch("finish_turn", {"intent": "TRIAGE"}) == {"ok": True}


def test_a_case_with_a_complaint_ends_its_turn_at_once(corpus: Corpus) -> None:
    toolbox = _toolbox(corpus)
    toolbox.session.assert_concept(CHEST_PAIN)

    assert toolbox.dispatch("finish_turn", {"intent": "TRIAGE"}) == {"ok": True}


# -- in the model's loop ----------------------------------------------------------


class _Scripted(FakeMessagesListChatModel):
    def bind_tools(self, tools: Any, *, tool_choice: str | None = None, **kwargs: Any) -> Any:
        return self


def _run(monkeypatch: pytest.MonkeyPatch, toolbox: AgentToolbox, calls: list[tuple[str, dict[str, Any]]]) -> dict:
    replies = [
        AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{i}", "type": "tool_call"}])
        for i, (name, args) in enumerate(calls)
    ]
    model = _Scripted(responses=[*replies, AIMessage(content="xong")])
    monkeypatch.setattr(dau, "_agents_cache", {"scripted": create_deep_agent(model=model, tools=dau._build_tools())})
    return dau.run_deepagent_understanding_loop(toolbox, MESSAGE, model="scripted")


def test_a_model_that_used_up_its_calls_can_still_record_the_complaint(
    corpus: Corpus, monkeypatch: pytest.MonkeyPatch
) -> None:
    toolbox = _toolbox(corpus)
    finish = ("finish_turn", {"intent": "TRIAGE"})

    _run(monkeypatch, toolbox, [
        *[("get_session_state", {})] * dau.MAX_TOOL_CALLS, finish, ("record_concept", {"concept_id": CHEST_PAIN}), finish,
    ])

    assert toolbox.session.concepts == {CHEST_PAIN}


def test_a_model_that_stops_after_being_sent_back_does_not_leave_the_turn_open(
    corpus: Corpus, monkeypatch: pytest.MonkeyPatch
) -> None:
    toolbox = _toolbox(corpus)

    outcome = _run(monkeypatch, toolbox, [("finish_turn", {"intent": "TRIAGE"})])

    assert toolbox.finished
    assert outcome["intent"] == "TRIAGE"


# -- the interview goes on with what is known ---------------------------------------


def _agent(corpus: Corpus, facts: dict[str, Any]) -> SimpleTriageAgent:
    def understanding(toolbox: AgentToolbox, _message: str) -> None:
        for fact_id, value in facts.items():
            assert toolbox.system_record_fact(fact_id, value, source="test")["ok"]
        toolbox.finish_turn(intent="TRIAGE")

    return SimpleTriageAgent(
        corpus=corpus, embedder=_zero, understanding_fn=understanding, phraser=lambda kind, _context: kind
    )


def test_facts_that_prove_an_emergency_do_not_wait_for_a_complaint(corpus: Corpus) -> None:
    agent = _agent(corpus, {"fact_target:vomiting_present": "YES", "fact_target:vomit_appearance": "BLOODY"})

    assert agent.process_turn("case", "nãy giờ ra toàn máu")["decision"]["matched_esi_levels"] == [2]


def test_the_same_question_is_not_asked_twice_when_facts_are_known(corpus: Corpus) -> None:
    agent = _agent(corpus, {"fact_target:systolic_bp": 120, "fact_target:diastolic_bp": 80})

    first = agent.process_turn("case", "huyết áp của tôi 120/80")
    second = agent.process_turn("case", "tôi vừa đo xong")

    assert first["message"] == DESCRIBE_THE_PROBLEM
    assert second["message"] != DESCRIBE_THE_PROBLEM


def test_a_message_that_said_nothing_is_asked_about(corpus: Corpus) -> None:
    turn = _agent(corpus, {}).process_turn("case", "ờ thì")

    assert turn["decision"]["action"] == "ASK_CLARIFICATION"
    assert turn["message"] == DESCRIBE_THE_PROBLEM
