"""Opt-in inference step for fact_target:resource_count, run at most once per
session by agent.py, only after every patient-answerable question has been
asked and the patient has confirmed there is nothing else to add.

fact_target:resource_count (how many distinct ED resource types -- labs,
imaging, IV fluids/medication, specialty consult, procedures -- a clinician
would likely order) is what every ESI 3/4/5 resource criterion predicts, but
its reporting_style is CLINICIAN_ONLY: the patient is never asked for it, and
nobody in the pilot may write it (tools.py refuses the model).

What this module returns is a hypothesis, never a fact (plan P0-04, 17/12/2026).
agent.py stores it as ``Session.resource_count_hypothesis``, apart from what
the patient reported, and it reaches no handoff as something they said. Under
the strict estimate policy (the default) it proves nothing: an ESI 3-5 case
without an authoritative count goes to the nurse as insufficient evidence, and
the hypothesis is kept only to check the estimator offline. Only the
simulation policy (``simple_agent_allow_resource_estimate_for_esi``) lets it
stand in, recorded on the session and labelled MODEL_ESTIMATE wherever it
shows. Either way it is computed from the same structured facts decision.py
reads (never from raw patient text), and decision.py's ordinary condition
check still decides every criterion -- the model cannot assert an ESI level.
A low-confidence guess is discarded rather than kept.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from openai import OpenAI

from .prompts import RESOURCE_COUNT_ESTIMATION_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


def estimate_resource_count(
    client: OpenAI,
    *,
    concepts: list[str],
    recorded_facts: list[dict[str, Any]],
    qualitative_observations: list[dict[str, str]],
    model: str | None = None,
) -> int | None:
    payload = {
        "concepts": concepts,
        "recorded_facts": recorded_facts,
        "qualitative_observations": qualitative_observations,
    }
    model_name = model or os.getenv("DEEP_TRIAGE_MODEL", "gpt-4.1-mini")
    logger.debug(
        "RESOURCE_COUNT_ESTIMATE input (model=%s) | %s", model_name, json.dumps(payload, ensure_ascii=False)
    )
    response = client.chat.completions.create(
        model=model_name,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": RESOURCE_COUNT_ESTIMATION_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    )
    text = response.choices[0].message.content or "{}"
    logger.debug("RESOURCE_COUNT_ESTIMATE output | %r", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict) or parsed.get("confident") is not True:
        return None
    value = parsed.get("resource_count")
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= 10):
        return None
    return value
