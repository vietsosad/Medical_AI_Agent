"""Does every danger alert reach the nurse, exactly once, under load and when the server dies?

The real application runs in its own process against a disposable PostgreSQL:

    docker run -d --name medtriage_queue_test -e POSTGRES_USER=eval -e POSTGRES_PASSWORD=disposable \\
        -e POSTGRES_DB=eval_sim -p 127.0.0.1:55439:5432 pgvector/pgvector:pg16
    export DATABASE_URL=postgresql+asyncpg://eval:disposable@127.0.0.1:55439/eval_sim
    export SYNC_DATABASE_URL=postgresql://eval:disposable@127.0.0.1:55439/eval_sim
    python scripts/init_db_schema_standalone.py --yes
    docker exec -i medtriage_queue_test psql -q -U eval -d eval_sim \\
        < database/migrations/20260901_simple_agent_corpus_data.sql
    python -m eval.queue_integrity --cases 1000 --out eval/results/queue_20261224.json
    docker rm -f medtriage_queue_test

``steady``  patients arrive at random moments (Poisson) and each sends one
opening that the phrase screen flags, then the same submission again, as a
double click does. A nurse's WebSocket listens. Then every case goes through
the desk: a second danger message replaces the alert, the old alert id is
refused, two nurses claim at the same moment, a decision with an old case
version is refused and one with the current version is stored.

``crash``  another group of patients, while the server process is killed
several times, each time with requests in flight. A patient's client sends
again with the same id until it gets an answer. Afterwards the nurse
reconnects and reads the queue and the event feed.

Only the alert path is exercised: it calls no model, so provider keys are
blank. ``NOTIFIED_WITHIN`` is the service target, fixed before the first run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import websockets

NOTIFIED_WITHIN = 2.0  # seconds from the patient's send to the nurse's screen
RETRY_EVERY = 0.5
HERE = Path(__file__).parent
API = "/api/v1/simple-triage"
DESK = "/api/v1/nurse-simple"
SECOND_MESSAGE = "Bây giờ tôi khó thở dữ dội."


@dataclass
class Patient:
    id: str
    headers: dict[str, str]
    message: str
    key: str = field(default_factory=lambda: str(uuid4()))
    sent: float = 0.0
    answered: float = 0.0
    reply: dict[str, Any] = field(default_factory=dict)
    cut_off: bool = False  # the server died while it held this patient's request

    @property
    def case(self) -> str:
        return self.reply["session_id"]


class Server:
    """The application in its own process, so that it can be killed like a crashed one."""

    def __init__(self, port: int, log: Path) -> None:
        self.url = f"http://127.0.0.1:{port}"
        self.socket = f"ws://127.0.0.1:{port}/api/v1/ws/simple-clinical"
        self._log = log.open("w", encoding="utf8")
        self._command = [sys.executable, "-m", "uvicorn", "src.main:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
        self._environment = {
            **os.environ, "OPENAI_API_KEY": "", "GOOGLE_API_KEY": "", "GROQ_API_KEY": "", "DEEPAGENT_RUNTIME_ENABLED": "false",
            "SIMPLE_AGENT_ENABLED": "true", "SIMPLE_AGENT_LANGSMITH_ENABLED": "false", "LANGCHAIN_TRACING_V2": "false",
            "LANGSMITH_TRACING": "false", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
        }
        self._process: subprocess.Popen[bytes] | None = None

    async def start(self) -> float:
        started = time.perf_counter()
        self._process = subprocess.Popen(self._command, env=self._environment, stdout=self._log, stderr=subprocess.STDOUT)
        async with httpx.AsyncClient() as http:
            while time.perf_counter() - started < 120:
                if self._process.poll() is not None:
                    raise SystemExit(f"the server ended while starting, see {self._log.name}")
                try:
                    if (await http.get(self.url + "/health/ready", timeout=5)).status_code == 200:
                        return time.perf_counter() - started
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.2)
        raise SystemExit("the server did not become ready in two minutes")

    def kill(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.wait()


def flagged_openings() -> list[str]:
    """Every distinct opening of the evaluation sets that the phrase screen flags."""
    from src.simple_agent.emergency_screen import screen_patient_message

    texts = [json.loads(line)["message"] for name in ("dev", "blind", "blind2")
             for line in (HERE / "screen_openings" / f"{name}.jsonl").read_text("utf8").splitlines()]
    texts += [json.loads(line)["presentation"]["initial_message"] for name in ("train", "validation", "test")
              for line in (HERE / "generated_mock_v2" / f"{name}.jsonl").read_text("utf8").splitlines()]
    return [text for text in dict.fromkeys(texts) if screen_patient_message(text) is not None]


def people(count: int, role: str) -> list[tuple[str, dict[str, str]]]:
    """New accounts written straight to the database, each with a signed-in header."""
    from sqlmodel import Session

    from src.models.db_models import User
    from src.services.db import sync_engine
    from src.services.security import create_access_token

    with Session(sync_engine, expire_on_commit=False) as db:
        users = [User(email=f"queue-{uuid4()}@local.test", role=role, full_name="Simulation") for _ in range(count)]
        db.add_all(users)
        db.commit()
    return [
        (user.id, {"Authorization": "Bearer " + create_access_token(subject=user.id, additional_claims={"role": role, "email": user.email})})
        for user in users
    ]


async def send(http: httpx.AsyncClient, patient: Patient) -> None:
    """One submission, sent again with the same id until the server answers."""
    body = {"client_message_id": patient.key, "message": patient.message}
    while True:
        try:
            answer = await http.post(API + "/start", headers=patient.headers, json=body)
            if answer.status_code < 500:
                break
        except (httpx.ConnectError, httpx.ConnectTimeout):
            pass
        except httpx.TransportError:
            patient.cut_off = True
        await asyncio.sleep(RETRY_EVERY)
    patient.answered = time.perf_counter()
    patient.reply = answer.raise_for_status().json()


async def listen(url: str, token: str, notified: dict[str, float]) -> None:
    """The nurse's screen: note when each flagged case is announced; reconnect when the line drops."""
    while True:
        try:
            async with websockets.connect(f"{url}?token={token}", max_queue=None) as line:
                async for frame in line:
                    payload = json.loads(frame).get("payload") or {}
                    if payload.get("event_type") == "CASE_FLAGGED":
                        notified.setdefault(payload["session_id"], time.perf_counter())
        except (OSError, websockets.WebSocketException):
            await asyncio.sleep(0.2)


async def whole_queue(http: httpx.AsyncClient, nurse: dict[str, str]) -> Counter[str]:
    """Every flagged case on the desk, read page by page as the screen does."""
    seen: Counter[str] = Counter()
    page = pages = 1
    while page <= pages:
        body = (await http.get(DESK + "/queue", headers=nurse, params={"page": page, "page_size": 100})).raise_for_status().json()
        seen.update(item["session_id"] for item in body["items"] if item["attention_required"])
        pages = body["pagination"]["total_pages"]
        page += 1
    return seen


async def feed(http: httpx.AsyncClient, nurse: dict[str, str]) -> Counter[str]:
    """Flag events a reconnecting nurse reads from the durable feed."""
    flagged: Counter[str] = Counter()
    after, more = 0, True
    while more:
        body = (await http.get(DESK + "/events", headers=nurse, params={"after_id": after, "limit": 500})).raise_for_status().json()
        flagged.update(event["session_id"] for event in body["events"] if event["event_type"] == "CASE_FLAGGED")
        after, more = body["last_id"], body["has_more"]
    return flagged


def stored_rows(patients: list[Patient], flags_each: int) -> int:
    """Patients with one case, one review row, one copy of the message and the right number of flag events."""
    from sqlalchemy import text

    from src.services.db import sync_engine

    query = text(
        """
        select s.patient_id, count(distinct s.session_id),
               count(distinct r.session_id),
               count(distinct m.id) filter (where m.sender = 'PATIENT' and m.client_message_id = any(:keys)),
               count(distinct e.id) filter (where e.event_type = 'CASE_FLAGGED')
        from simple_agent_chat_sessions s
        left join simple_agent_nurse_reviews r on r.session_id = s.session_id
        left join simple_agent_chat_messages m on m.session_id = s.session_id
        left join simple_agent_case_events e on e.session_id = s.session_id
        where s.patient_id = any(:ids) group by s.patient_id
        """
    )
    with sync_engine.connect() as db:
        rows = db.execute(query, {"ids": [p.id for p in patients], "keys": [p.key for p in patients]}).all()
    return sum(tuple(row[1:]) == (1, 1, 1, flags_each) for row in rows)


async def desk(http: httpx.AsyncClient, nurses: list[dict[str, str]], patient: Patient) -> dict[str, bool]:
    """One flagged case from alert to stored decision, with every stale request it must refuse."""
    path = f"{DESK}/cases/{patient.case}"

    async def read() -> dict[str, Any]:
        return (await http.get(path, headers=nurses[0])).raise_for_status().json()

    async def acknowledge(alert: str) -> httpx.Response:
        return await http.post(path + "/acknowledge-alert", headers=nurses[0], json={"alert_id": alert})

    def refused(answer: httpx.Response, code: str) -> bool:
        detail = answer.json().get("detail") if answer.status_code == 409 else None
        return isinstance(detail, dict) and detail.get("code") == code

    before = await read()
    second = await http.post(
        f"{API}/chat/{patient.case}", headers=patient.headers,
        json={"client_message_id": str(uuid4()), "message": SECOND_MESSAGE},
    )
    second.raise_for_status()
    now = await read()
    old_alert, new_alert = await acknowledge(before["alert_id"]), await acknowledge(now["alert_id"])
    version = new_alert.raise_for_status().json()["case_version"]

    claims = await asyncio.gather(*(
        http.post(path + "/claim", headers=nurse, json={"version": version, "action": "CLAIM"}) for nurse in nurses
    ))
    won = [index for index, claim in enumerate(claims) if claim.status_code == 200]
    one_winner = len(won) == 1 and all(claim.status_code == 409 for i, claim in enumerate(claims) if i not in won)
    winner = nurses[won[0]] if won else nurses[0]
    decision = {"decision_type": "ADJUST_ESI", "final_esi": 2, "reason_code": "OTHER", "note": "Synthetic workflow check only"}
    stale = await http.post(path + "/decision", headers=winner, json={**decision, "version": version})
    stored = await http.post(path + "/decision", headers=winner, json={**decision, "version": claims[won[0]].json()["case_version"] if won else version})
    seen = (await http.get(f"{API}/sessions/{patient.case}", headers=patient.headers)).raise_for_status().json()
    return {
        "old_alert_id_refused": before["alert_id"] != now["alert_id"] and refused(old_alert, "ALERT_SUPERSEDED"),
        "current_alert_acknowledged": bool(new_alert.json()["alert_acknowledged_at"]),
        "one_of_two_simultaneous_claims_wins": one_winner,
        "old_case_version_refused": refused(stale, "CASE_VERSION_CONFLICT"),
        "decision_stored_and_shown_to_patient": stored.status_code == 200 and seen["review_status"] == "HANDED_OFF" and seen["final_esi"] == 2,
    }


def milliseconds(seconds: list[float]) -> dict[str, float]:
    ordered = sorted(seconds)
    return {
        "median": round(ordered[len(ordered) // 2] * 1000, 1),
        "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] * 1000, 1),
        "max": round(ordered[-1] * 1000, 1),
    }


async def arrive(http: httpx.AsyncClient, patients: list[Patient], rate: float, rng: random.Random) -> None:
    """Random arrivals. The clock of a patient starts at the planned moment, so a slow server cannot hide its queue."""
    begin, due, jobs = time.perf_counter(), 0.0, []
    for patient in patients:
        due += rng.expovariate(rate)
        await asyncio.sleep(max(0.0, begin + due - time.perf_counter()))
        patient.sent = begin + due
        jobs.append(asyncio.create_task(send(http, patient)))
    await asyncio.gather(*jobs)


async def steady(server: Server, patients: list[Patient], nurses: list[dict[str, str]], rate: float, rng: random.Random) -> dict[str, Any]:
    notified: dict[str, float] = {}
    limits = httpx.Limits(max_connections=64)
    async with httpx.AsyncClient(base_url=server.url, timeout=60, limits=limits) as http:
        screen = asyncio.create_task(listen(server.socket, nurses[0]["Authorization"].split()[1], notified))
        await asyncio.sleep(1)
        await arrive(http, patients, rate, rng)
        again = [await http.post(API + "/start", headers=p.headers, json={"client_message_id": p.key, "message": p.message}) for p in patients]
        await asyncio.sleep(1)
        screen.cancel()
        queue = await whole_queue(http, nurses[0])
        once_stored = stored_rows(patients, flags_each=1)

        gate = asyncio.Semaphore(8)

        async def at_the_desk(patient: Patient) -> dict[str, bool]:
            async with gate:
                return await desk(http, nurses, patient)

        handled = await asyncio.gather(*(at_the_desk(patient) for patient in patients))
        left = await whole_queue(http, nurses[0])

    waits = [notified[p.case] - p.sent for p in patients if p.case in notified]
    return {
        "cases": len(patients),
        "arrivals_per_second": rate,
        "checks": {
            "patient_told_to_call_115": sum("115" in p.reply["message"] and bool(p.reply["decision"].get("safety_alert")) for p in patients),
            "reply_says_stored_and_is_stored_once": min(once_stored, sum(bool(p.reply["decision"].get("turn_recorded")) for p in patients)),
            "same_submission_again_gives_the_same_case": sum(
                a.status_code == 200 and a.json()["session_id"] == p.case and a.json().get("replayed") is True for a, p in zip(again, patients, strict=True)),
            "announced_to_the_nurse": len(waits),
            "announced_within_target": sum(wait <= NOTIFIED_WITHIN for wait in waits),
            "in_the_queue_exactly_once": sum(queue[p.case] == 1 for p in patients),
            **{name: sum(row[name] for row in handled) for name in handled[0]},
            "left_the_queue_after_the_decision": sum(p.case not in left for p in patients),
        },
        "cases_in_queue_not_sent": len(set(queue) - {p.case for p in patients}),
        "patient_has_the_instruction_ms": milliseconds([p.answered - p.sent for p in patients]),
        "nurse_is_notified_ms": milliseconds(waits),
    }


async def crash(server: Server, patients: list[Patient], nurse: dict[str, str], rate: float, kills: int, rng: random.Random) -> dict[str, Any]:
    """Patients keep arriving; each kill falls while the server is answering a burst of them."""
    burst, share, restarts, sudden = 24, len(patients) // kills, [], []
    limits = httpx.Limits(max_connections=128)
    async with httpx.AsyncClient(base_url=server.url, timeout=60, limits=limits) as http:
        for index in range(kills):
            group = patients[index * share: (index + 1) * share if index < kills - 1 else None]
            calm, rush = group[burst:], group[:burst]
            arrivals = asyncio.create_task(arrive(http, calm, rate, rng))
            await asyncio.sleep(len(calm) / rate / 2)
            jobs = []
            for patient in rush:
                patient.sent = time.perf_counter()
                jobs.append(asyncio.create_task(send(http, patient)))
            answered = rng.randint(1, burst // 2)
            while sum(job.done() for job in jobs) < answered:
                await asyncio.sleep(0.001)
            sudden.append(sum(not job.done() for job in jobs))
            server.kill()
            restarts.append(round(await server.start(), 1))
            await asyncio.gather(arrivals, *jobs)
        queue, events = await whole_queue(http, nurse), await feed(http, nurse)
    cut = [p for p in patients if p.cut_off]
    return {
        "cases": len(patients),
        "server_kills": kills,
        "restart_seconds": restarts,
        "waiting_for_an_answer_at_each_kill": sudden,
        "requests_the_kill_cut_off": len(cut),
        "of_these_already_stored_when_sent_again": sum(p.reply.get("replayed") is True for p in cut),
        "checks": {
            "patient_got_the_115_instruction": sum("115" in p.reply["message"] for p in patients),
            "stored_exactly_once": stored_rows(patients, flags_each=1),
            "in_the_queue_exactly_once": sum(queue[p.case] == 1 for p in patients),
            "in_the_event_feed_exactly_once": sum(events[p.case] == 1 for p in patients),
        },
        "cases_in_queue_not_sent": len(set(queue) - {p.case for p in patients}),
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    rng = random.Random(20261224)
    texts = flagged_openings()
    rng.shuffle(texts)
    log = Path(tempfile.gettempdir()) / "medtriage_queue_server.log"
    server = Server(args.port, log)
    first_start = await server.start()
    try:
        crowd = [
            Patient(id=user, headers=headers, message=texts[index % len(texts)])
            for index, (user, headers) in enumerate(people(2 * args.cases, "PATIENT"))
        ]
        nurses = [headers for _, headers in people(2, "CLINICAL_NURSE")]
        calm = await steady(server, crowd[: args.cases], nurses, args.rate, rng)
        print(json.dumps(calm, indent=1), flush=True)
        broken = await crash(server, crowd[args.cases:], nurses[0], args.rate, args.kills, rng)
    finally:
        server.kill()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return {
        "measured_at": datetime.now(UTC).isoformat(),
        "commit": commit,
        "service_target": f"the nurse's screen is told within {NOTIFIED_WITHIN:g} s of the patient's send",
        "distinct_openings": len(texts),
        "server_start_seconds": round(first_start, 1),
        "steady": calm,
        "crash": broken,
        "setup": "one uvicorn process and PostgreSQL 16 in Docker on the same machine; no model is called",
        "machine": f"{platform.platform()}, {platform.processor()}",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=int, default=1000, help="per phase")
    parser.add_argument("--rate", type=float, default=10.0, help="arrivals per second")
    parser.add_argument("--kills", type=int, default=5)
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    for name in ("DATABASE_URL", "SYNC_DATABASE_URL"):
        target = urlsplit(os.environ.get(name, ""))
        if (target.hostname, target.port, target.path) != ("127.0.0.1", 55439, "/eval_sim"):
            raise SystemExit(f"{name} must be the disposable database at 127.0.0.1:55439/eval_sim")
    result = asyncio.run(run(args))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf8", newline="\n")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    complete = all(value == phase["cases"] for phase in (result["steady"], result["crash"]) for value in phase["checks"].values())
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
