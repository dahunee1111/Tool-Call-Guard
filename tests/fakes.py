"""테스트 전용 상태 읽기 구현체와 게이트. 실제 게이트가 아니다 (실제 게이트는 12~17일차)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from tool_call_guard.airline.state import (
    AIRLINE_POLICY_NOW,
    FlightSegmentView,
    ReservationView,
    UserView,
)
from tool_call_guard.core import GateResult, StateUnavailable, ToolCall


@dataclass
class FakeAirlineState:
    """사전에서 값을 돌려주는 읽기 구현체. unavailable=True면 모든 조회에서 StateUnavailable을 던진다."""

    users: dict[str, UserView] = field(default_factory=dict)
    reservations: dict[str, ReservationView] = field(default_factory=dict)
    flight_statuses: dict[tuple[str, str], str] = field(default_factory=dict)
    current_time: datetime = AIRLINE_POLICY_NOW
    unavailable: bool = False

    def _check(self) -> None:
        if self.unavailable:
            raise StateUnavailable("fake backend is down")

    def get_user(self, user_id: str) -> UserView | None:
        self._check()
        return self.users.get(user_id)

    def get_reservation(self, reservation_id: str) -> ReservationView | None:
        self._check()
        return self.reservations.get(reservation_id)

    def get_flight_status(self, flight_number: str, date: str) -> str | None:
        self._check()
        return self.flight_statuses.get((flight_number, date))

    def now(self) -> datetime:
        self._check()
        return self.current_time


def reservation(reservation_id: str = "RES001", cabin: str = "economy", **overrides) -> ReservationView:
    values = dict(
        reservation_id=reservation_id,
        user_id="user_1",
        origin="JFK",
        destination="LAX",
        flight_type="one_way",
        cabin=cabin,
        flights=(FlightSegmentView("HAT001", "2024-05-20", "JFK", "LAX", 200),),
        passenger_count=1,
        created_at=datetime(2024, 5, 1, 10, 0, 0),
        total_baggages=0,
        nonfree_baggages=0,
        insurance=False,
    )
    values.update(overrides)
    return ReservationView(**values)


@dataclass
class CabinGate:
    """테스트 전용: 예약 좌석 등급이 blocked_cabin이면 차단한다. 상태 읽기를 쓰는 게이트의 예."""

    gate_id: str = "test_cabin"
    version: int = 1
    tool_names: frozenset[str] = frozenset({"update_reservation_flights"})
    rule_refs: tuple[str, ...] = ("policy.md:110",)
    blocked_cabin: str = "basic_economy"

    def check(self, call: ToolCall, state) -> GateResult:
        res = state.get_reservation(call.arguments["reservation_id"])
        if res is None:
            return GateResult.undecidable(self.gate_id, self.rule_refs, why="reservation not found")
        facts = {"cabin": res.cabin}
        if res.cabin == self.blocked_cabin:
            return GateResult.block(
                self.gate_id,
                self.rule_refs,
                reason=f"Reservation {res.reservation_id} is {res.cabin}.",
                hint="Test hint: keep the same flights.",
                facts=facts,
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)


@dataclass
class FixedGate:
    """테스트 전용: 항상 같은 결과를 내는 게이트."""

    gate_id: str
    outcome: str = "allow"
    version: int = 1
    tool_names: frozenset[str] = frozenset({"update_reservation_flights"})
    rule_refs: tuple[str, ...] = ("policy.md:0",)

    def check(self, call: ToolCall, state) -> GateResult:
        if self.outcome == "block":
            return GateResult.block(
                self.gate_id, self.rule_refs, reason=f"{self.gate_id} reason", hint=f"{self.gate_id} hint"
            )
        return GateResult.allow(self.gate_id, self.rule_refs)


@dataclass
class BuggyGate:
    """테스트 전용: 버그로 예외를 내는 게이트."""

    gate_id: str = "test_buggy"
    version: int = 1
    tool_names: frozenset[str] = frozenset({"update_reservation_flights"})
    rule_refs: tuple[str, ...] = ("policy.md:0",)

    def check(self, call: ToolCall, state) -> GateResult:
        return {}["missing"]  # KeyError
