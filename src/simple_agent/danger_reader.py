"""Second reading of a patient message: danger that no phrase rule recognises.

The deterministic screen (``emergency_screen``) answers first, and a hit never
waits for this. When it stays quiet, one small model call reads the same
message next to the agent's turn (docs/adr/ADR-0004). It can only raise:

- it picks from a closed list of signs with labels written here, so no wording
  of the model's reaches the patient or the nurse;
- it must quote the message. Words that are not in the message are no evidence
  and void the reading;
- it never names an ESI level, and "nothing seen" is stored as just that: the
  interview goes on, and nobody is told that there is no danger;
- a timeout, a provider error or a malformed answer is ``UNAVAILABLE``. That is
  stored with the turn as well, never read as "nothing seen".

An answer of three words or fewer ("có ạ", "8 trên 10") is left to the
interview, whose rules read it against the question: it has no words of its own
to quote.

The signs are engineering vocabulary, PENDING_CLINICAL_REVIEW, like the screen's.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from .corpus import fold
from .emergency_screen import EmergencySignal
from .prompts import DANGER_READER_SYSTEM_PROMPT, DANGER_SIGNS

logger = logging.getLogger(__name__)

SIGN_FOUND = "SIGN_FOUND"
NOTHING_SEEN = "NOTHING_SEEN"
UNAVAILABLE = "UNAVAILABLE"
NOT_RUN = "NOT_RUN"  # switched off, or a bare answer
_BARE_ANSWER_WORDS = 3
READER_RULE_PREFIX = "SA_READER_"  # tells a stored alert of this reader from one of the screen's


@dataclass(frozen=True)
class DangerReading:
    status: str
    signal: EmergencySignal | None = None
    problem: str | None = None  # why the reading is UNAVAILABLE

    def as_dict(self) -> dict[str, Any]:
        """What the stored turn keeps about the reading (never shown to the patient)."""
        shown: dict[str, Any] = {"status": self.status}
        if self.signal is not None:
            shown["rule_id"] = self.signal.rule_id
        if self.problem is not None:
            shown["problem"] = self.problem
        return shown


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text)))


def _quoted(quote: str, message: str) -> str:
    """The parts of ``quote`` that are in the message; models like to join separate parts into one quote."""
    text = f" {_words(message)} "
    parts = [part.strip() for part in re.split(r"[.…,;:\n]+", quote)]
    return " … ".join(part for part in parts if len(_words(part).split()) > 1 and f" {_words(part)} " in text)


def _reading(answer: Any, message: str) -> DangerReading:
    """The model's answer, held to the contract above."""
    if not isinstance(answer, dict) or not isinstance(answer.get("danger"), bool):
        return DangerReading(UNAVAILABLE, problem="MALFORMED")
    if not answer["danger"]:
        return DangerReading(NOTHING_SEEN)
    sign = DANGER_SIGNS.get(str(answer.get("sign")))
    quote = _quoted(str(answer.get("quote") or ""), message)
    if sign is None:
        return DangerReading(UNAVAILABLE, problem="UNKNOWN_SIGN")
    if not quote:
        return DangerReading(UNAVAILABLE, problem="QUOTE_NOT_IN_MESSAGE")
    kind, label = sign
    return DangerReading(SIGN_FOUND, EmergencySignal(f"{READER_RULE_PREFIX}{answer['sign']}_V1", kind, label, quote))


def read_for_danger(
    client: OpenAI, message: str, *, question: str | None = None, model: str | None = None, timeout: float = 8.0
) -> DangerReading:
    """Read one message. Never raises: whatever goes wrong is an ``UNAVAILABLE`` reading."""
    if question and len(_words(message).split()) <= _BARE_ANSWER_WORDS:
        return DangerReading(NOT_RUN)
    try:
        response = client.with_options(timeout=timeout, max_retries=0).chat.completions.create(
            model=model or os.getenv("DEEP_TRIAGE_MODEL", "gpt-4.1-mini"),
            temperature=0,
            max_tokens=200,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": DANGER_READER_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(
                    {"previous_question": question, "message": message}, ensure_ascii=False
                )},
            ],
        )
        reading = _reading(json.loads(response.choices[0].message.content or ""), message)
    except json.JSONDecodeError:
        reading = DangerReading(UNAVAILABLE, problem="MALFORMED")
    except Exception as exc:
        reading = DangerReading(UNAVAILABLE, problem=type(exc).__name__)
    if reading.status == UNAVAILABLE:
        logger.warning("simple_agent: the second reading for danger is unavailable | %s", reading.problem)
    return reading
