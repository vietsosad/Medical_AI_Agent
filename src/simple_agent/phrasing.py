"""Phase C: turns a decision already made by ``decision.py`` into natural,
jargon-free Vietnamese. This step cannot introduce clinical facts -- it only
phrases a fact target to ask about, or a final matched/unmatched outcome.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from openai import OpenAI

from .prompts import (
    CONFIRMATION_PHRASING_SYSTEM_PROMPT,
    OUTCOME_PHRASING_SYSTEM_PROMPT,
    QUESTION_PHRASING_SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)


def _call(client: OpenAI, kind: str, system_prompt: str, payload: dict[str, Any], model: str | None) -> str:
    model_name = model or os.getenv("DEEP_TRIAGE_MODEL", "gpt-4.1-mini")
    logger.debug("PHASE C %s input (model=%s) | fields=%s", kind, model_name, sorted(payload))
    response = client.chat.completions.create(
        model=model_name,
        temperature=0.3,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    )
    text = (response.choices[0].message.content or "").strip()
    logger.debug("PHASE C %s output | length=%d", kind, len(text))
    return text


def phrase_question(
    client: OpenAI,
    *,
    fact_target: dict[str, Any],
    needs_precision: bool,
    history: list[tuple[str, str]],
    subject: dict[str, Any] | None = None,
    topic_shift: bool = False,
    profile_hints: dict[str, Any] | None = None,
    model: str | None = None,
) -> str:
    payload = {
        "fact_target_id": fact_target["fact_target_id"],
        "name": fact_target["name"],
        "reporting_style": fact_target.get("reporting_style", "CLINICIAN_ONLY"),
        "lay_terms": fact_target.get("lay_terms", ""),
        "severity_anchors": fact_target.get("severity_anchors"),
        "needs_precision": needs_precision,
        "subject": subject or {"type": "SELF"},
        "recent_conversation": [{"speaker": speaker, "text": text} for speaker, text in history[-4:]],
        # See agent.py's topic_shift computation: true when this question is
        # an unrelated red-flag/differential check, not a follow-up to what
        # was just asked -- lets phrase_question add a short transition
        # instead of sounding like a non-sequitur.
        "topic_shift": topic_shift,
    }
    if profile_hints:
        payload["confirmed_profile"] = profile_hints
    return _call(client, "phrase_question", QUESTION_PHRASING_SYSTEM_PROMPT, payload, model)


def phrase_confirmation(
    client: OpenAI,
    *,
    recorded_concepts: list[str],
    recorded_facts: list[dict[str, Any]],
    subject: dict[str, Any] | None = None,
    model: str | None = None,
) -> str:
    payload = {
        "recorded_concepts": recorded_concepts,
        "recorded_facts": recorded_facts,
        "subject": subject or {"type": "SELF"},
    }
    return _call(client, "phrase_confirmation", CONFIRMATION_PHRASING_SYSTEM_PROMPT, payload, model)


def phrase_outcome(
    client: OpenAI,
    *,
    matched: bool,
    esi_levels: list[str],
    subject: dict[str, Any] | None = None,
    model: str | None = None,
) -> str:
    payload = {"matched": matched, "esi_levels": esi_levels, "subject": subject or {"type": "SELF"}}
    return _call(client, "phrase_outcome", OUTCOME_PHRASING_SYSTEM_PROMPT, payload, model)


def emergency_outcome_message(esi_level: int, subject: dict[str, Any] | None = None) -> str:
    """Fixed closing message for a decisive ESI 1/2 match -- never sent to a model.

    The outcome prompt only says the data "lines up with" a level and never
    tells anyone to act, and a provider failure here would turn a match that
    decision.py has already made into a 502 that persists nothing. The one
    message that must say "call 115 now" is therefore not left to an LLM.
    """
    subject = subject or {"type": "SELF"}
    other = subject.get("type") == "OTHER_PERSON"
    label = (subject.get("label") or "người bạn đang hỏi giúp") if other else ""
    described = f"Những gì bạn mô tả về {label}" if other else "Những gì bạn mô tả"
    closing = (
        "Đây không phải chẩn đoán; hồ sơ đã được chuyển vào hàng đợi để nhân viên y tế xác nhận."
    )
    if esi_level == 1:
        return (
            f"{described} khớp với tiêu chí ở mức khẩn cấp cao nhất (ESI 1). "
            f"Hãy gọi cấp cứu 115 ngay{f' cho {label}' if other else ''}. {closing}"
        )
    go = f"{label[:1].upper()}{label[1:]} nên được đưa" if other else "Bạn nên"
    return (
        f"{described} khớp với tiêu chí ở mức khẩn cấp (ESI 2). "
        f"{go} đến cơ sở cấp cứu ngay bây giờ, không chờ đợi; nếu tình trạng nặng lên, hãy gọi 115. {closing}"
    )
