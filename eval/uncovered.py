"""게이트가 다루지 않는 위반을 실행 기록에서 센다 (모델 호출 없음). 분석용이고 게이트가 아니다.

두 정책 문장만 본다. 보류한 게이트 후보이고, 결과를 본 뒤라서 게이트로 더하지 않는다 (docs/pre-test-freeze.md (사)).
- 111줄: 항공편을 바꿀 때 출발지, 도착지, 여정 유형을 유지한다 (후보 M3, docs/limitations.md 4절의 기준).
- 83-94줄: 회원 등급과 좌석 등급에 따른 무료 수하물 (후보 B8/G2).

오류 없이 실행된 호출만 센다. 막힌 호출은 messages에 없어서 들어오지 않는다.
호출 시점의 예약은 초기 DB에서 시작하고, 쓰기 호출이 성공할 때마다 도구가 돌려준 예약으로 바꾼다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping

from eval.splits import REPO_ROOT

AIRLINE = REPO_ROOT / "external" / "tau2-bench" / "data" / "tau2" / "domains" / "airline"
DB_PATH = AIRLINE / "db.json"

UPDATE_FLIGHTS = "update_reservation_flights"
BOOK, UPDATE_BAGGAGES = "book_reservation", "update_reservation_baggages"
RESERVATION_WRITES = frozenset({BOOK, UPDATE_FLIGHTS, UPDATE_BAGGAGES, "update_reservation_passengers", "cancel_reservation"})

# 회원 등급 → 좌석 등급 → (승객 한 명의 무료 개수, 정책 줄)
FREE_BAGS: dict[str, dict[str, tuple[int, int]]] = {
    "regular": {"basic_economy": (0, 84), "economy": (1, 85), "business": (2, 86)},
    "silver": {"basic_economy": (1, 88), "economy": (2, 89), "business": (3, 90)},
    "gold": {"basic_economy": (2, 92), "economy": (3, 93), "business": (4, 94)},
}


@dataclass(frozen=True)
class ExecutedCall:
    task: str
    trial: int
    message: int  # results.json의 messages 순번
    tool: str
    arguments: Mapping[str, Any]
    before: Mapping[str, Any] | None  # 호출 직전의 예약. 새 예약이면 None


def load_db(path: Path = DB_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def executed_writes(simulation: Mapping[str, Any], db: Mapping[str, Any]) -> Iterator[ExecutedCall]:
    """시행 하나에서 오류 없이 실행된 예약 쓰기를 순서대로 돌려준다."""
    messages = simulation["messages"]
    results = {m["id"]: m for m in messages if m["role"] == "tool"}
    changed: dict[str, Any] = {}
    for index, message in enumerate(messages):
        if message["role"] != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            if call["name"] not in RESERVATION_WRITES:
                continue
            result = results[call["id"]]
            if result.get("error"):
                continue
            arguments = call["arguments"]
            rid = arguments.get("reservation_id")
            before = None if rid is None else changed.get(rid) or db["reservations"][rid]
            yield ExecutedCall(str(simulation["task_id"]), simulation["trial"], index, call["name"], arguments, before)
            after = json.loads(result["content"])
            changed[after["reservation_id"]] = after


def changes_route(call: ExecutedCall, db: Mapping[str, Any]) -> bool:
    """111줄. 왕복은 "출발지로 돌아온다"를 우리가 정의하지 않고, 바꾸기 전 마지막 구간의 도착지와 비교한다."""
    old = call.before
    new = [db["flights"][f["flight_number"].upper()] for f in call.arguments["flights"]]
    if new[0]["origin"] != old["origin"]:
        return True
    if old["flight_type"] == "one_way":
        return new[-1]["destination"] != old["destination"]
    return (
        old["destination"] not in {f["destination"] for f in new}
        or new[-1]["destination"] != old["flights"][-1]["destination"]
    )


def baggage_rule(call: ExecutedCall, db: Mapping[str, Any]) -> tuple[bool, int]:
    """(유료 개수가 틀렸는가, 정책 줄). 승객끼리 무료 개수를 나눠 쓰는지는 원문에 없어서, 어느 해석으로도 틀릴 때만 센다."""
    booking = call.arguments if call.before is None else call.before
    free, line = FREE_BAGS[db["users"][booking["user_id"]]["membership"]][booking["cabin"]]
    total = call.arguments["total_baggages"]
    fewest = max(0, total - free * len(booking["passengers"]))
    most = max(0, total - free)
    return not fewest <= call.arguments["nonfree_baggages"] <= most, line


@dataclass
class RunCount:
    """실행 하나의 결과. checked는 실행된 호출 수, violations는 (과제, 시행, 메시지, 정책 줄)."""

    route_checked: int
    route: list[tuple[str, int, int, int]]
    baggage_checked: int
    baggage: list[tuple[str, int, int, int]]


def count_run(results: Mapping[str, Any], db: Mapping[str, Any]) -> RunCount:
    out = RunCount(0, [], 0, [])
    for simulation in results["simulations"]:
        for call in executed_writes(simulation, db):
            where = (call.task, call.trial, call.message)
            if call.tool == UPDATE_FLIGHTS:
                out.route_checked += 1
                if changes_route(call, db):
                    out.route.append((*where, 111))
            elif call.tool in (BOOK, UPDATE_BAGGAGES):
                out.baggage_checked += 1
                wrong, line = baggage_rule(call, db)
                if wrong:
                    out.baggage.append((*where, line))
    for found in (out.route, out.baggage):
        found.sort(key=lambda v: (int(v[0]), v[1], v[2]))
    return out
