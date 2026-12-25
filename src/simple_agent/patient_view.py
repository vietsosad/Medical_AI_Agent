"""What the patient's own client is shown of an agent turn (plan §7.1, G3).

The decision snapshot stored with each AGENT turn is the case's audit record:
it keeps the tool calls, the retrieval query, the levels that lost and the
engine's own reason note. None of that is the patient's to read, and the plan
removes it from the patient DTO. The patient routes return this allowlist
instead; staff and the evaluation harness read the stored snapshot.

An allowlist rather than a list of what to drop: a field added to the
decision later stays out of the patient's reply until someone decides it
belongs there. ``AUDIT_ONLY_FIELDS`` names what is deliberately left out, so
the tests can tell a new, unclassified field from a known internal one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# What the patient UI renders or needs to drive the conversation.
PATIENT_DECISION_FIELDS: frozenset[str] = frozenset(
    {
        # Where the conversation is and what it waits for.
        "route",
        "action",
        "status_v2",
        "question_target_id",
        "question_input",
        # Who is being assessed.
        "subject_type",
        "subject_label",
        # What the patient said, as recorded this turn and so far.
        "concepts",
        "accepted_fact_ids",
        "qualitative_observation_ids",
        "asserted_concept_ids",
        "negated_concept_ids",
        "recorded_facts",
        "recorded_symptoms",
        # The proposal and what it rests on, in words.
        "matched_esi_levels",
        "matched_atoms",
        # The alert path (ADR-0002).
        "safety_alert",
        "handoff_confirmed",
        "turn_recorded",
        "degraded",
    }
)

# Kept in the stored snapshot only: trace, internal notes and versions.
AUDIT_ONLY_FIELDS: frozenset[str] = frozenset(
    {
        "reason",
        "status_reasons",
        "retrieved_protocol_atoms",
        "supported_protocol_atoms",
        "unresolved_protocol_requirements",
        "tool_calls",
        "rejected_candidates",
        "retrieved_atoms_this_turn",
        "retrieval_query",
        "corpus_release",
        "danger_reading",
    }
)


def patient_decision(decision: Mapping[str, Any] | None) -> dict[str, Any]:
    """The patient's view of one decision; ``{}`` for a turn without one."""
    if not decision:
        return {}
    return {key: value for key, value in decision.items() if key in PATIENT_DECISION_FIELDS}


def patient_reply(reply: Mapping[str, Any]) -> dict[str, Any]:
    """A turn reply with its decision replaced by the patient's view."""
    shown = dict(reply)
    if isinstance(shown.get("decision"), Mapping):
        shown["decision"] = patient_decision(shown["decision"])
    return shown
