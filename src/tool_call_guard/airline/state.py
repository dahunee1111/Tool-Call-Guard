"""항공 도메인의 데이터 상태 읽기 인터페이스 (읽기 전용).

- 쓰기 메서드가 없다. 돌려주는 값은 바꿀 수 없는 우리 자료형이다 (τ²-bench 자료형이 아님).
- 메서드마다 항공 도메인의 읽기 도구가 대응한다:
    get_user          ↔ get_user_details
    get_reservation   ↔ get_reservation_details
    get_flight_status ↔ get_flight_status
  그래서 측정용 루프(τ²-bench 환경)와 MCP 프록시(읽기 도구 호출)가 같은 인터페이스를 구현할 수 있다.
  실제 구현체는 9번 작업에서 정한다.
- 구현체는 호출 사이에 값을 기억하지 않는다. 판정마다 그 시점의 데이터를 본다.
- 데이터를 가져오지 못하면 None이 아니라 StateUnavailable을 던진다. None은 "그런 항목이 없다"는 뜻이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Protocol, runtime_checkable

from tool_call_guard.core import StateRead

# τ²-bench 항공 도메인의 쓰기 도구 (src/tau2/domains/airline/tools.py, @is_tool(ToolType.WRITE)).
AIRLINE_WRITE_TOOLS = frozenset(
    {
        "book_reservation",
        "cancel_reservation",
        "update_reservation_baggages",
        "update_reservation_flights",
        "update_reservation_passengers",
        "send_certificate",
    }
)

# τ²-bench 항공 도메인의 쓰기가 아닌 도구: READ 6개와 GENERIC 2개(calculate, transfer_to_human_agents).
# 모두 mutates_state=False다. 쓰기 목록과 합치면 항공 도구 전체다 (tests/test_airline_tool_lists.py가 고정 커밋과 대조).
# 판정 서비스는 두 목록 어디에도 없는 도구를 "모르는 도구"로 다룬다 (on_unknown_tool).
AIRLINE_READ_TOOLS = frozenset(
    {
        "get_user_details",
        "get_reservation_details",
        "get_flight_status",
        "list_all_airports",
        "search_direct_flight",
        "search_onestop_flight",
        "calculate",
        "transfer_to_human_agents",
    }
)

# 정책 문서 3줄: "The current time is 2024-05-15 15:00:00 EST."
AIRLINE_POLICY_NOW = datetime(2024, 5, 15, 15, 0, 0)


@dataclass(frozen=True)
class PaymentMethodView:
    payment_id: str
    source: str  # "credit_card" | "gift_card" | "certificate"
    amount: float | None = None  # 기프트카드와 바우처의 잔액. 신용카드는 None.


@dataclass(frozen=True)
class UserView:
    user_id: str
    membership: str  # "regular" | "silver" | "gold"
    payment_methods: tuple[PaymentMethodView, ...] = ()

    def payment(self, payment_id: str) -> PaymentMethodView | None:
        return next((p for p in self.payment_methods if p.payment_id == payment_id), None)


@dataclass(frozen=True)
class FlightSegmentView:
    flight_number: str
    date: str  # YYYY-MM-DD
    origin: str
    destination: str
    price: int


@dataclass(frozen=True)
class ReservationView:
    reservation_id: str
    user_id: str
    origin: str
    destination: str
    flight_type: str  # "one_way" | "round_trip"
    cabin: str  # "basic_economy" | "economy" | "business"
    flights: tuple[FlightSegmentView, ...]
    passenger_count: int
    created_at: datetime
    total_baggages: int
    nonfree_baggages: int
    insurance: bool
    status: str | None = None  # "cancelled" 또는 None


@runtime_checkable
class AirlineStateReader(Protocol):
    def get_user(self, user_id: str) -> UserView | None: ...

    def get_reservation(self, reservation_id: str) -> ReservationView | None: ...

    def get_flight_status(self, flight_number: str, date: str) -> str | None: ...

    def now(self) -> datetime: ...


@dataclass
class RecordingStateReader:
    """다른 구현체를 감싸 어떤 조회를 했는지 기록한다. 값 자체는 바꾸지 않고 그대로 넘긴다."""

    inner: AirlineStateReader
    reads: list[StateRead] = field(default_factory=list)

    def get_user(self, user_id: str) -> UserView | None:
        value = self.inner.get_user(user_id)
        self.reads.append(StateRead("get_user", (user_id,), value is not None))
        return value

    def get_reservation(self, reservation_id: str) -> ReservationView | None:
        value = self.inner.get_reservation(reservation_id)
        self.reads.append(StateRead("get_reservation", (reservation_id,), value is not None))
        return value

    def get_flight_status(self, flight_number: str, date: str) -> str | None:
        value = self.inner.get_flight_status(flight_number, date)
        self.reads.append(StateRead("get_flight_status", (flight_number, date), value is not None))
        return value

    def now(self) -> datetime:
        value = self.inner.now()
        self.reads.append(StateRead("now", (), True))
        return value


def record_airline_reads(state: AirlineStateReader) -> tuple[RecordingStateReader, Callable[[], list[StateRead]]]:
    """조회 기록기를 씌운다: (감싼 상태, 기록을 돌려주는 함수). 판정 서비스와 에이전트 루프가 주입받는 모양이다."""
    recorder = RecordingStateReader(state)
    return recorder, lambda: list(recorder.reads)
