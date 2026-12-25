"""What a turn leaves the case waiting on, in a versioned vocabulary (plan §6.3).

``route``/``action`` keep their meaning for existing clients. ``status_v2``
says, in the plan's vocabulary, what the case now waits on, and
``status_reasons`` why. With it, an ending without enough evidence is no
longer recorded as a proposal, a dashboard leaves it out of the override
rate, and an evaluation can tell a deferral to the nurse from a wrong level.

Pure constants and one mapping: no I/O, no model, no corpus.
"""

from __future__ import annotations

#: Bump when a status is added, removed or changes meaning.
STATUS_V2_VERSION = "2026-12-17"

NEED_PATIENT_INFO = "NEED_PATIENT_INFO"
"""One more patient-answerable question is open; no level is implied."""
AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
"""Every askable fact is resolved; the patient is asked to confirm the summary."""
PROPOSED = "PROPOSED"
"""Exactly one ESI level is proven by a satisfied criterion; it awaits the nurse."""
INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
"""The interview ended without a proven criterion: no level, no decision citation."""
ALERT = "ALERT"
"""The emergency screen flagged the message: fixed guidance, staff alerted, no level."""
NOT_TRIAGE = "NOT_TRIAGE"
"""A non-clinical, clarifying or refused turn; the case's triage state is unchanged."""
RETRIEVAL_FAILURE = "RETRIEVAL_FAILURE"
"""The agent could not run (model or retrieval failure, timeout); the case is kept."""

STATUSES = frozenset(
    {NEED_PATIENT_INFO, AWAITING_CONFIRMATION, PROPOSED, INSUFFICIENT_EVIDENCE, ALERT, NOT_TRIAGE, RETRIEVAL_FAILURE}
)
#: Statuses that end the interview: the case goes to the nurse queue.
TERMINAL_STATUSES = frozenset({PROPOSED, INSUFFICIENT_EVIDENCE})

# -- why a case ended without a proposal (several may hold at once) -----------
NO_PROVEN_CRITERION = "NO_PROVEN_CRITERION"
"""No criterion in play has a fully satisfied branch."""
RESOURCE_COUNT_NEEDS_CLINICIAN = "RESOURCE_COUNT_NEEDS_CLINICIAN"
"""An ESI 3-5 criterion is proven but for the resource count only staff may give."""
PATIENT_STOPPED = "PATIENT_STOPPED"
"""The patient asked to stop answering before the evidence was complete."""
QUESTION_BUDGET_REACHED = "QUESTION_BUDGET_REACHED"
"""The per-session question budget ran out before the evidence was complete."""
PROOF_NOT_VERIFIED = "PROOF_NOT_VERIFIED"
"""A level was proposed, but its proof failed the independent check; it is withheld (proof.py)."""

# -- why a finished case was decided again --------------------------------------
RESOURCE_COUNT_ENTERED = "RESOURCE_COUNT_ENTERED"
"""Staff entered the resource count, and the same criteria were evaluated again with it."""


def status_for(route: str, action: str, proposed_esi: int | None) -> str:
    """The ``status_v2`` of an agent turn from its legacy route/action.

    An alert or a failed turn never reaches here: the API sets ``ALERT`` and
    ``RETRIEVAL_FAILURE`` itself, because those paths do not run the agent.
    """
    if route != "TRIAGE":
        return NOT_TRIAGE
    if action == "ASK_NEXT":
        return NEED_PATIENT_INFO
    if action == "ASK_CONFIRMATION":
        return AWAITING_CONFIRMATION
    if action in {"RETURN_MATCH", "RETURN_INCOMPLETE"}:
        return PROPOSED if proposed_esi is not None else INSUFFICIENT_EVIDENCE
    return NOT_TRIAGE
