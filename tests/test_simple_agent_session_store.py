"""The engine-state store keeps the model's resource estimate apart (plan P0-04).

The estimate is a hypothesis, not something the patient said: it has its own
field, survives a reload and a subject switch with the person it was made
for, and a row saved before the field existed reads as "no estimate kept".
"""

from __future__ import annotations

from src.simple_agent.persistence import deserialize_session, serialize_session
from src.simple_agent.session import Session


def test_the_hypothesis_survives_a_reload_and_old_rows_read_as_none() -> None:
    session = Session(resource_count_hypothesis=2, resource_count_hypothesis_used=True)

    restored = deserialize_session(serialize_session(session))
    legacy_row = serialize_session(Session())
    del legacy_row["resource_count_hypothesis"], legacy_row["resource_count_hypothesis_used"]
    legacy = deserialize_session(legacy_row)

    assert (restored.resource_count_hypothesis, restored.resource_count_hypothesis_used) == (2, True)
    assert (legacy.resource_count_hypothesis, legacy.resource_count_hypothesis_used) == (None, False)


def test_the_hypothesis_is_never_stored_as_a_fact() -> None:
    session = Session(facts={"fact_target:heart_rate": 92}, resource_count_hypothesis=3)

    row = serialize_session(session)

    assert row["facts"] == {"fact_target:heart_rate": 92}
    assert row["resource_count_hypothesis"] == 3


def test_the_hypothesis_belongs_to_its_subject() -> None:
    session = Session(resource_count_hypothesis=2, resource_count_hypothesis_used=True)

    session.switch_subject("OTHER_PERSON", "con của bạn")
    assert (session.resource_count_hypothesis, session.resource_count_hypothesis_used) == (None, False)
    restored = deserialize_session(serialize_session(session))  # parked across a reload too
    restored.switch_subject("SELF")

    assert (restored.resource_count_hypothesis, restored.resource_count_hypothesis_used) == (2, True)
