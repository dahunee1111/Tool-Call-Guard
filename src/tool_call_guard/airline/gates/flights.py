"""항공편 변경 게이트 (update_reservation_flights).

M2 basic economy 항공편 변경 금지 (policy.md 110줄, 117줄과 함께 읽는다):
  110 "Basic economy flights cannot be modified."
  117 "In other cases, all reservations, including basic economy, can change cabin without changing the flights."
  113 "The API does not check these for the agent, so the agent must make sure the rules apply before calling the API!"
해석 (docs/limitations.md 4절): 어느 해석으로도 위반일 때만 막는다.

M5 비행한 구간이 있으면 좌석 등급 변경 금지 (policy.md 116줄):
  116 "Cabin cannot be changed if any flight in the reservation has already been flown."
비행한 구간의 정의는 gates/segments.py (X3과 같다).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from tool_call_guard.airline.gates.common import malformed
from tool_call_guard.airline.gates.segments import segment_statuses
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


class NoCabinChangeAfterFlown:
    """M5: 새 등급이 현재 등급과 다르고, 현재 예약의 구간 중 하나라도 비행했으면(flying, landed) 차단한다.

    - "any flight in the reservation"은 호출 전 예약에 있는 구간이다 (새 flights 인자가 아니다).
    - 등급이 같으면 허용하고 구간 상태를 읽지 않는다.
    - 일부 구간의 상태를 찾지 못했을 때: 다른 구간이 비행했으면 차단, 아니면 판정 불가 (결정 7)
    - 읽는 상태: get_reservation(reservation_id), 등급이 바뀔 때 구간마다 get_flight_status
    - 판정 불가: reservation_id나 cabin이 문자열이 아님, 예약이 없음, 위의 경우
    """

    gate_id = "no_cabin_change_after_flown"
    version = 1
    tool_names = frozenset({"update_reservation_flights"})
    rule_refs = ("policy.md:116",)

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        reservation_id, new_cabin = call.arguments.get("reservation_id"), call.arguments.get("cabin")
        if not isinstance(reservation_id, str) or not isinstance(new_cabin, str):
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why=malformed("reservation_id or cabin is missing or not a string")
            )
        reservation = state.get_reservation(reservation_id)
        if reservation is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="reservation not found", facts={"reservation_id": reservation_id}
            )

        facts = {
            "reservation_id": reservation_id,
            "reservation_status": reservation.status,
            "current_cabin": reservation.cabin,
            "requested_cabin": new_cabin,
        }
        if new_cabin == reservation.cabin:
            return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)

        statuses = segment_statuses(reservation, state)
        facts["segments"] = [s.as_fact() for s in statuses]
        flown = [s for s in statuses if s.flown]
        if flown:
            first = flown[0]
            return GateResult.block(
                self.gate_id,
                self.rule_refs,
                reason=(
                    f"Flight {first.flight_number} on {first.date} in this reservation has already been flown "
                    f"(status: {first.status}), so the cabin cannot be changed. The call would change the cabin "
                    f"from {reservation.cabin} to {new_cabin}."
                ),
                hint=f"Keep the cabin as {reservation.cabin}.",
                facts=facts,
            )
        if any(s.unknown for s in statuses):
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="status of some flight segments not found", facts=facts
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
