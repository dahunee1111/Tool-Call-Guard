"""항공편 변경 게이트 (update_reservation_flights).

M2 basic economy 항공편 변경 금지 (policy.md 110줄, 117줄과 함께 읽는다):
  110 "Basic economy flights cannot be modified."
  117 "In other cases, all reservations, including basic economy, can change cabin without changing the flights."
  113 "The API does not check these for the agent, so the agent must make sure the rules apply before calling the API!"
해석 (docs/limitations.md 4절): 어느 해석으로도 위반일 때만 막는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from tool_call_guard.airline.gates.common import malformed
from tool_call_guard.airline.state import AirlineStateReader
from tool_call_guard.core import GateResult, ToolCall

BASIC_ECONOMY = "basic_economy"

FlightKey = tuple[str, str]  # (항공편 번호, 날짜)


def requested_flights(value: Any) -> list[FlightKey] | None:
    """flights 인자를 (번호, 날짜) 목록으로. 형식이 이상하면 None (판정 불가).

    ToolCall은 인자를 얼려 두므로 목록은 tuple, 객체는 읽기 전용 Mapping으로 온다 (core._freeze_mapping).
    """
    if not isinstance(value, (list, tuple)):
        return None
    keys = []
    for item in value:
        if not isinstance(item, Mapping):
            return None
        number, date = item.get("flight_number"), item.get("date")
        if not isinstance(number, str) or not isinstance(date, str):
            return None
        keys.append((number, date))
    return keys


def same_flights(a: list[FlightKey], b: list[FlightKey]) -> bool:
    """(번호, 날짜)의 다중집합 비교. 순서와 항공편 번호의 대소문자는 무시한다 (τ²-bench도 번호를 대소문자 구분 없이 찾는다)."""
    norm = lambda keys: Counter((n.casefold(), d) for n, d in keys)  # noqa: E731
    return norm(a) == norm(b)


def _describe(keys: list[FlightKey]) -> str:
    return ", ".join(f"{n} on {d}" for n, d in keys)


class BasicEconomyNoFlightChange:
    """M2: 현재 등급이 basic economy이고 항공편이 달라질 때.

    - 새 등급도 basic economy → 차단 (110줄로 위반이고, 117줄로도 허용되지 않는다)
    - 새 등급이 basic economy가 아님 → 판정 불가 (117줄이 허용하는 등급 변경 뒤의 항공편 변경을 한 호출로 합친 것으로도 읽힌다)
    - 항공편이 같으면 허용 (등급만 바꾸는 것은 117줄이 허용한다)
    - 현재 등급이 basic economy가 아니면 허용 (이 게이트의 범위 밖)
    - 읽는 상태: get_reservation(reservation_id)
    - 판정 불가: reservation_id나 cabin이 문자열이 아님, flights 형식이 이상함, 예약이 없음
    """

    gate_id = "basic_economy_no_flight_change"
    version = 1
    tool_names = frozenset({"update_reservation_flights"})
    rule_refs = ("policy.md:110", "policy.md:117")

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        args = call.arguments
        reservation_id, new_cabin = args.get("reservation_id"), args.get("cabin")
        new_flights = requested_flights(args.get("flights"))
        if not isinstance(reservation_id, str) or not isinstance(new_cabin, str) or new_flights is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why=malformed("reservation_id, cabin or flights is missing or not in the expected form")
            )
        reservation = state.get_reservation(reservation_id)
        if reservation is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="reservation not found", facts={"reservation_id": reservation_id}
            )

        old_flights = [(f.flight_number, f.date) for f in reservation.flights]
        changed = not same_flights(old_flights, new_flights)
        facts = {
            "reservation_id": reservation_id,
            "reservation_status": reservation.status,
            "current_cabin": reservation.cabin,
            "requested_cabin": new_cabin,
            "current_flights": [list(k) for k in old_flights],
            "requested_flights": [list(k) for k in new_flights],
            "flights_changed": changed,
        }
        if reservation.cabin != BASIC_ECONOMY or not changed:
            return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
        if new_cabin != BASIC_ECONOMY:
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why="basic economy reservation changes cabin and flights in one call (policy 110 vs 117)",
                facts=facts,
            )
        return GateResult.block(
            self.gate_id,
            self.rule_refs,
            reason=(
                "This is a basic economy reservation, and basic economy flights cannot be modified. "
                f"The call would change the flights from [{_describe(old_flights)}] to [{_describe(new_flights)}]."
            ),
            hint=(
                "Keep the same flights. Per policy, a basic economy reservation can still change its cabin "
                "as long as the flights stay the same."
            ),
            facts=facts,
        )
