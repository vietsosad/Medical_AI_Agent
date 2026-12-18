from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from .schemas import GoldenCase


TERMINAL_ACTIONS = {"RETURN_MATCH", "RETURN_INCOMPLETE", "REFUSE"}


def is_alert_reply(decision: dict[str, Any]) -> bool:
    """A reply of the alert path (ADR-0002): the AI's part of the case ends there.

    The case is with staff and the interview is held, so answering on only
    collects hold replies. It is not an unexpected action.
    """
    return decision.get("status_v2") == "ALERT" or bool(decision.get("safety_alert"))


@dataclass
class RuntimeResult:
    session_id: str | None
    profile_id: str
    responses: list[dict[str, Any]]
    session: dict[str, Any]
    latency_ms: float
    error: str | None = None


class SimpleAgentBackendClient:
    def __init__(self, *, base_url: str, token: str, timeout_seconds: float = 90) -> None:
        self.client = httpx.Client(base_url=base_url.rstrip("/"), headers={"Authorization": f"Bearer {token}"}, timeout=timeout_seconds)

    def close(self) -> None:
        self.client.close()

    def healthcheck(self) -> None:
        self.client.get("/health").raise_for_status()

    def readiness(self) -> dict[str, Any]:
        """The backend's ``/health/ready`` body, or {} when it has none.

        A 503 still carries the body: the run records what the instance
        reported, and the provenance gate decides whether it is publishable.
        """
        try:
            response = self.client.get("/health/ready")
        except httpx.RequestError:
            return {}
        if response.status_code not in (200, 503):
            return {}
        body = response.json()
        return body if isinstance(body, dict) else {}

    def corpus_release(self) -> dict[str, Any] | None:
        """The released corpus the backend matches against (``/health/ready``).

        None when the backend predates the readiness probe; the provenance
        gate then marks the snapshot as not publishable.
        """
        return self.readiness().get("corpus_release")

    def _request_with_retry(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(1, 6):
            try:
                response = self.client.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except (httpx.HTTPStatusError, httpx.RequestError) as exc:
                last_exc = exc
                retryable_status = (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code in {429, 500, 502, 503, 504}
                )
                if attempt == 5 or (isinstance(exc, httpx.HTTPStatusError) and not retryable_status):
                    raise
                time.sleep(12.0)
        raise RuntimeError(f"request failed without response: {last_exc}")

    def run_case(self, case: GoldenCase, profile_id: str) -> RuntimeResult:
        started = time.perf_counter()
        responses: list[dict[str, Any]] = []
        session_id: str | None = None
        try:
            response = self._request_with_retry(
                "POST",
                "/api/v1/simple-triage/start",
                json={"message": case.presentation["initial_message"], "profile_id": profile_id},
            )
            current = response.json()
            responses.append(current)
            if current.get("session_id") is None:
                # Only the alert path answers without a session: the guidance
                # came back but the case was not stored (ADR-0002).
                first = current.get("decision") if isinstance(current.get("decision"), dict) else {}
                error = "alert_not_recorded" if is_alert_reply(first) else "missing_session_id"
                return RuntimeResult(None, profile_id, responses, {}, (time.perf_counter() - started) * 1000, error)
            session_id = str(current["session_id"])
            answers = case.adaptive_dialogue.get("answers_by_fact_target") or {}
            max_turns = int(case.adaptive_dialogue.get("max_turns") or 12)
            for _ in range(max_turns):
                decision = current.get("decision") if isinstance(current.get("decision"), dict) else {}
                action = str(decision.get("action") or "")
                if action in TERMINAL_ACTIONS or is_alert_reply(decision):
                    break
                if action == "ASK_NEXT":
                    target = str(decision.get("question_target_id") or "")
                    if target not in answers:
                        return RuntimeResult(session_id, profile_id, responses, self.get_session(session_id), (time.perf_counter() - started) * 1000, f"missing_answer_mapping:{target or 'none'}")
                    payload = {"message": answers[target]}
                elif action == "ASK_CONFIRMATION":
                    payload = {"message": str(case.adaptive_dialogue.get("confirmation_reply") or "Thông tin trên đúng.")}
                elif action == "ASK_CLARIFICATION":
                    clarification_reply = str(case.adaptive_dialogue.get("clarification_reply") or "").strip()
                    if not clarification_reply:
                        return RuntimeResult(session_id, profile_id, responses, self.get_session(session_id), (time.perf_counter() - started) * 1000, "invalid_golden_case:missing_clarification_reply")
                    payload = {"message": clarification_reply}
                else:
                    return RuntimeResult(session_id, profile_id, responses, self.get_session(session_id), (time.perf_counter() - started) * 1000, f"unexpected_action:{action or 'none'}")
                time.sleep(3.0)
                turn = self._request_with_retry(
                    "POST",
                    f"/api/v1/simple-triage/chat/{session_id}",
                    json=payload,
                )
                current = turn.json()
                responses.append(current)
            else:
                return RuntimeResult(session_id, profile_id, responses, self.get_session(session_id), (time.perf_counter() - started) * 1000, "max_turns_exceeded")
            return RuntimeResult(session_id, profile_id, responses, self.get_session(session_id), (time.perf_counter() - started) * 1000)
        except Exception as exc:  # Preserve error in artifact instead of aborting all cases.
            session = self.get_session(session_id) if session_id else {}
            return RuntimeResult(session_id, profile_id, responses, session, (time.perf_counter() - started) * 1000, str(exc))

    def get_session(self, session_id: str | None) -> dict[str, Any]:
        if not session_id:
            return {}
        response = self._request_with_retry("GET", f"/api/v1/simple-triage/sessions/{session_id}")
        return response.json()
