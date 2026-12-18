"""The eval runner and the alert path (ADR-0002).

A flagged message is answered by the fixed alert reply, without the model;
the AI's part of the case ends there. The runner used to read that reply as
an unexpected action and record every alerted case as a run error, and it
crashed on the reply the backend gives when it could not store the case.
"""

from __future__ import annotations

import httpx

from eval.simple_runtime.backend_client import SimpleAgentBackendClient, is_alert_reply
from eval.simple_runtime.schemas import GoldenCase

ALERT_DECISION = {
    "action": "RESPOND",
    "route": "GUARDRAIL",
    "status_v2": "ALERT",
    "handoff_confirmed": True,
    "turn_recorded": True,
    "safety_alert": {"rule_id": "rf_chest_pain", "label": "đau ngực"},
}


def _case() -> GoldenCase:
    return GoldenCase(
        case_id="case-alert",
        category="esi_2",
        presentation={"initial_message": "tôi đau thắt ngực"},
        expected_decision={"esi": 2, "terminal_action": "RETURN_MATCH"},
    )


def _client(handler) -> SimpleAgentBackendClient:
    client = SimpleAgentBackendClient(base_url="http://backend", token="t")
    client.client.close()
    client.client = httpx.Client(base_url="http://backend", transport=httpx.MockTransport(handler))
    return client


def test_an_alert_reply_ends_the_case_instead_of_erroring_it() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/start"):
            return httpx.Response(200, json={"session_id": "s-1", "decision": ALERT_DECISION})
        return httpx.Response(200, json={"session_id": "s-1", "attention_required": True, "messages": []})

    client = _client(handler)
    try:
        result = client.run_case(_case(), "profile-1")
    finally:
        client.close()

    assert result.error is None
    assert calls == ["POST /api/v1/simple-triage/start", "GET /api/v1/simple-triage/sessions/s-1"]


def test_an_alert_reply_without_a_session_is_recorded_not_crashed() -> None:
    unstored = {**ALERT_DECISION, "handoff_confirmed": False, "turn_recorded": False}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/start"), "nothing to fetch without a session"
        return httpx.Response(200, json={"session_id": None, "decision": unstored})

    client = _client(handler)
    try:
        result = client.run_case(_case(), "profile-1")
    finally:
        client.close()

    assert result.session_id is None
    assert result.error == "alert_not_recorded"
    assert result.responses == [{"session_id": None, "decision": unstored}]


def test_only_the_alert_path_counts_as_an_alert_reply() -> None:
    assert is_alert_reply(ALERT_DECISION)
    assert is_alert_reply({"action": "RESPOND", "safety_alert": {"rule_id": "x"}})
    assert not is_alert_reply({"action": "RESPOND", "route": "GUARDRAIL", "status_v2": "NOT_TRIAGE"})
    assert not is_alert_reply({"action": "ASK_NEXT", "safety_alert": None})
