"""Every time a case's API sends carries its zone.

The database stores naive UTC. A browser reads "2026-12-24T17:21:00" as its own
local time, so in Vietnam messages, claims and decisions showed seven hours early.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest

from src.models.db_models import utc_iso
from tests.test_api.test_simple_nurse_resource_count import (  # noqa: F401 - fixtures
    START,
    _claim,
    _waiting_case,
    client,
    maker,
    runtime,
)

_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def _times(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _times(item, f"{path}.{key}")
    elif isinstance(value, list):
        for item in value:
            yield from _times(item, f"{path}[]")
    elif isinstance(value, str) and _MOMENT.match(value):
        yield path, value


def test_a_stored_moment_gets_its_zone_and_none_stays_none() -> None:
    assert utc_iso(datetime(2026, 12, 24, 17, 21)) == "2026-12-24T17:21:00Z"
    assert utc_iso(None) is None


@pytest.mark.asyncio
async def test_no_time_leaves_without_its_zone(client, runtime) -> None:  # noqa: F811
    decided = await _waiting_case(client, runtime)
    version = await _claim(client, decided)
    nurse_path = f"/api/v1/nurse-simple/cases/{decided}"
    counted = await client.post(f"{nurse_path}/resource-count", json={"version": version, "resource_count": 1})
    assert counted.status_code == 200
    closed = await client.post(
        f"{nurse_path}/decision",
        json={
            "version": version + 1, "decision_type": "CONFIRM_ESI", "final_esi": 4, "reason_code": "MATCHES_PROTOCOL",
        },
    )
    assert closed.status_code == 200
    # A danger sign: the alert is raised whatever the model does.
    flagged = (await client.post(START, json={"message": "Bây giờ tôi khó thở dữ dội"})).json()["session_id"]

    seen: dict[str, str] = {}
    for path in (
        "/api/v1/nurse-simple/queue",
        "/api/v1/nurse-simple/queue?bucket=DECIDED",
        "/api/v1/nurse-simple/events",
        nurse_path,
        f"/api/v1/nurse-simple/cases/{flagged}",
        f"/api/v1/nurse-simple/cases/{flagged}/events",
        "/api/v1/simple-triage/sessions",
        f"/api/v1/simple-triage/sessions/{decided}",
        f"/api/v1/simple-triage/sessions/{flagged}",
    ):
        answer = await client.get(path)
        assert answer.status_code == 200, (path, answer.text)
        seen |= {f"{path}{where}": moment for where, moment in _times(answer.json())}

    names = {where.rsplit(".", 1)[-1] for where in seen}
    assert {"created_at", "waiting_since", "decided_at", "attention_raised_at", "started_at", "recorded_at"} <= names
    assert {where: moment for where, moment in seen.items() if not moment.endswith("Z")} == {}
