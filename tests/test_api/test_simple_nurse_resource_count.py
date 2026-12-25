"""``POST /nurse-simple/cases/{id}/resource-count``: the nurse gives the one fact only staff may.

The AI's own conclusion stays as it was stored; the recount is the case's next
decision record, verified the same way, and is still only a proposal.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlmodel import select

from src.models.db_models import SimpleAgentDecisionRecord, SimpleAgentNurseReview
from src.simple_agent.session import Session
from tests.test_api.test_simple_triage_p0_regressions import (  # noqa: F401 - fixtures
    _breathless_session,
    _case,
    _event_payloads,
    _events,
    _turn,
    client,
    maker,
    runtime,
)

REASONS = ["NO_PROVEN_CRITERION", "RESOURCE_COUNT_NEEDS_CLINICIAN"]
START = "/api/v1/simple-triage/start"


def _abdominal_pain() -> Session:
    return Session(
        concepts={"concept:abdominal_pain"},
        concept_order=["concept:abdominal_pain"],
        facts={"fact_target:abdominal_pain_present": "YES"},
        seen_atom_ids=["atom:esi_4_single_resource_abdominal_case", "atom:esi_3_multi_resource_abdominal_case"],
        history=[("patient", "tôi bị đau bụng âm ỉ")],
    )


async def _open(http, fake, session: Session, turn: dict[str, Any], message: str = "tôi bị đau bụng âm ỉ") -> str:
    fake.exported, fake.next_result = session, turn
    return (await http.post(START, json={"message": message})).json()["session_id"]


async def _waiting_case(http, fake) -> str:
    return await _open(http, fake, _abdominal_pain(), _turn("RETURN_INCOMPLETE", reasons=REASONS))


async def _claim(http, session_id: str) -> int:
    path = f"/api/v1/nurse-simple/cases/{session_id}"
    version = (await http.get(path)).json()["case_version"]
    claimed = await http.post(f"{path}/claim", json={"version": version, "action": "CLAIM"})
    assert claimed.status_code == 200
    return claimed.json()["case_version"]


async def _records(sessions, session_id: str) -> list[SimpleAgentDecisionRecord]:
    async with sessions() as db:
        rows = await db.exec(
            select(SimpleAgentDecisionRecord)
            .where(SimpleAgentDecisionRecord.session_id == session_id)
            .order_by(SimpleAgentDecisionRecord.version)
        )
        return list(rows.all())


@pytest.mark.asyncio
async def test_the_nurses_count_turns_a_waiting_case_into_a_verified_proposal(client, runtime, maker) -> None:  # noqa: F811
    session_id = await _waiting_case(client, runtime)
    path = f"/api/v1/nurse-simple/cases/{session_id}"
    before = (await client.get(path)).json()
    assert before["resource_count"] == {"needed": True, "value": None}
    assert (before["ai_proposed_esi"], before["sbar"]["kind"]) == (None, "INTAKE")
    version = await _claim(client, session_id)
    [ai_record] = await _records(maker, session_id)
    ai_hash = ai_record.content_sha256

    entered = await client.post(f"{path}/resource-count", json={"version": version, "resource_count": 1})

    assert entered.status_code == 200, entered.text
    assert (entered.json()["ai_proposed_esi"], entered.json()["case_version"]) == (4, version + 1)
    after = (await client.get(path)).json()
    assert after["resource_count"] == {"needed": True, "value": 1}  # staff may still correct it
    assert (after["ai_proposed_esi"], after["final_action"]) == (4, "RETURN_MATCH")
    assert (after["sbar"]["kind"], after["sbar"]["record"]["version"]) == ("PROPOSAL", 2)
    assert after["sbar"]["record"]["note"].startswith("Bản ghi sau khi nhân viên y tế nhập số nguồn lực (phiên bản 2")
    # Nothing is decided for the nurse, and the AI's own conclusion is untouched.
    assert (after["review_status"], after["final_esi"]) == ("ASSIGNED", None)
    first, second = await _records(maker, session_id)
    assert (first.content_sha256, first.proposed_esi) == (ai_hash, None)
    assert (second.proposed_esi, second.verification_status) == (4, "VERIFIED")
    event = (await _event_payloads(maker, session_id))["RESOURCE_COUNT_RECORDED"]
    assert (event["resource_count"], event["previous_esi"], event["ai_proposed_esi"]) == (1, None, 4)
    assert runtime.calls == 1  # the interview's own turn: no model is asked again

    confirmed = await client.post(
        f"{path}/decision",
        json={"version": version + 1, "decision_type": "CONFIRM_ESI", "final_esi": 4, "reason_code": "MATCHES_PROTOCOL"},
    )
    assert confirmed.status_code == 200 and confirmed.json()["final_esi"] == 4
    closed = (await client.get(path)).json()
    assert closed["resource_count"] == {"needed": False, "value": 1}


@pytest.mark.asyncio
async def test_the_nurse_can_correct_a_count_before_deciding(client, runtime, maker) -> None:  # noqa: F811
    session_id = await _waiting_case(client, runtime)
    path = f"/api/v1/nurse-simple/cases/{session_id}/resource-count"
    version = await _claim(client, session_id)

    levels = []
    for step, count in enumerate((1, 2)):
        levels.append((await client.post(path, json={"version": version + step, "resource_count": count})).json())

    assert [answer["ai_proposed_esi"] for answer in levels] == [4, 3]
    assert [record.proposed_esi for record in await _records(maker, session_id)] == [None, 4, 3]
    assert (await _case(maker, session_id)).ai_proposed_esi == 3
    assert (await _event_payloads(maker, session_id))["RESOURCE_COUNT_RECORDED"]["previous_resource_count"] == 1


@pytest.mark.asyncio
async def test_two_counts_on_one_version_only_one_is_kept(client, runtime, maker) -> None:  # noqa: F811
    session_id = await _waiting_case(client, runtime)
    path = f"/api/v1/nurse-simple/cases/{session_id}/resource-count"
    version = await _claim(client, session_id)

    answers = await asyncio.gather(
        *(client.post(path, json={"version": version, "resource_count": count}) for count in (1, 2))
    )

    assert sorted(answer.status_code for answer in answers) == [200, 409]
    kept = next(answer.json() for answer in answers if answer.status_code == 200)
    assert (await _case(maker, session_id)).ai_proposed_esi == kept["ai_proposed_esi"]
    assert len(await _records(maker, session_id)) == 2
    assert (await _events(maker, session_id)).count("RESOURCE_COUNT_RECORDED") == 1


@pytest.mark.asyncio
async def test_only_the_nurse_holding_the_case_enters_a_count(client, runtime, maker) -> None:  # noqa: F811
    session_id = await _waiting_case(client, runtime)
    path = f"/api/v1/nurse-simple/cases/{session_id}/resource-count"

    unclaimed = await client.post(path, json={"version": 0, "resource_count": 1})
    version = await _claim(client, session_id)
    stale = await client.post(path, json={"version": version - 1, "resource_count": 1})
    impossible = [await client.post(path, json={"version": version, "resource_count": n}) for n in (-1, 11)]

    assert (unclaimed.status_code, stale.status_code) == (409, 409)
    assert stale.json()["detail"]["code"] == "CASE_VERSION_CONFLICT"
    assert [answer.status_code for answer in impossible] == [422, 422]
    assert len(await _records(maker, session_id)) == 1


@pytest.mark.asyncio
async def test_a_flagged_case_is_not_sorted_by_resources(client, runtime, maker) -> None:  # noqa: F811
    """ESI asks about danger first: a case with an alert waits for a person, not for a count."""
    session_id = await _waiting_case(client, runtime)
    await client.post(f"/api/v1/simple-triage/chat/{session_id}", json={"message": "tôi vừa ngất xỉu"})
    path = f"/api/v1/nurse-simple/cases/{session_id}"
    version = await _claim(client, session_id)

    refused = await client.post(f"{path}/resource-count", json={"version": version, "resource_count": 0})

    assert (await client.get(path)).json()["resource_count"]["needed"] is False
    assert refused.status_code == 409 and "chốt mức ESI trực tiếp" in refused.json()["detail"]
    assert (await _case(maker, session_id)).ai_proposed_esi is None


@pytest.mark.asyncio
async def test_a_level_the_patients_report_proves_is_not_reopened_by_a_count(client, runtime, maker) -> None:  # noqa: F811
    session_id = await _open(client, runtime, _breathless_session(), _turn("RETURN_MATCH", [2]), "tôi thấy khó thở")
    version = await _claim(client, session_id)

    refused = await client.post(
        f"/api/v1/nurse-simple/cases/{session_id}/resource-count", json={"version": version, "resource_count": 0}
    )

    assert refused.status_code == 409
    assert (await _case(maker, session_id)).ai_proposed_esi == 2
    async with maker() as db:
        review = (await db.exec(select(SimpleAgentNurseReview).where(SimpleAgentNurseReview.session_id == session_id))).one()
    assert review.version == version
