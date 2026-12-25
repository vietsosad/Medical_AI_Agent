"""One JSON chat call against any OpenAI-compatible endpoint, with token accounting."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import Counter
from typing import Any

import httpx

ENDPOINTS = {
    "openai": ("https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "GOOGLE_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
}
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}

usage: Counter[tuple[str, str]] = Counter()  # (provider/model, "prompt" | "completion" | "calls")
_usage_lock = threading.Lock()


def ask_json(provider: str, model: str, prompt: str, *, system: str = "", timeout: float = 120, **options: Any) -> Any:
    """The parsed JSON reply. Raises after twelve failed attempts, never invents one."""
    url, key_name = ENDPOINTS[provider]
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = {"model": model, "messages": messages, "response_format": {"type": "json_object"}, **options}
    error, wait = "no attempt", 0.0
    for attempt in range(12):
        if attempt:
            time.sleep(wait or min(60, 2 * 2**attempt))
        wait = 0.0
        try:
            reply = httpx.post(
                url, headers={"Authorization": f"Bearer {os.environ[key_name]}"}, json=body, timeout=timeout
            )
        except httpx.HTTPError as exc:
            error = type(exc).__name__
            continue
        if reply.status_code in _RETRY_STATUS:
            error = f"HTTP {reply.status_code}"
            wait = min(120.0, float(reply.headers.get("retry-after") or 0))
            continue
        if reply.status_code >= 400:
            raise RuntimeError(f"{provider}/{model}: HTTP {reply.status_code} {reply.text[:300]}")
        data = reply.json()
        name = f"{provider}/{model}"
        with _usage_lock:
            usage[name, "calls"] += 1
            usage[name, "prompt"] += data.get("usage", {}).get("prompt_tokens", 0)
            usage[name, "completion"] += data.get("usage", {}).get("completion_tokens", 0)
        text = re.sub(r"^```(?:json)?|```$", "", data["choices"][0]["message"]["content"].strip()).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            error = "reply was not JSON"
    raise RuntimeError(f"{provider}/{model}: {error}")


def usage_report() -> dict[str, dict[str, int]]:
    report: dict[str, dict[str, int]] = {}
    for (name, kind), count in sorted(usage.items()):
        report.setdefault(name, {})[kind] = count
    return report
