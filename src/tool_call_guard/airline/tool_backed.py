"""읽기 도구를 불러 항공 상태를 읽는 구현체 (9번 설계 2.1 가안).

도구를 부르는 방법은 밖에서 함수(`call_tool`)로 받는다:
- 측정용 루프: τ²-bench 에이전트가 받은 읽기 도구 객체를 메시지 없이 직접 부른다 (`agents.tau2_state`).
- MCP 프록시: 같은 이름의 읽기 도구를 MCP로 부른다 (25-27일차).
그래서 이 모듈은 τ²-bench에 의존하지 않는다.

`call_tool(name, arguments)`의 약속:
- 결과를 돌려준다. 사전이거나 `model_dump()`가 있는 객체(pydantic)다.
- 항목이 없으면 `NotFound`를 던진다.
- 그 밖의 예외는 "데이터를 읽지 못함"으로 보고 `StateUnavailable`로 바꾼다.

결과를 우리 자료형으로 바꾸는 단계에서 난 예외는 바꾸지 않고 그대로 올려 보낸다.
데이터 형식을 잘못 이해한 것은 우리 코드의 버그이기 때문이다 (등록기가 GateBugError로 바꾼다).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Mapping

from tool_call_guard.airline.state import (
    AIRLINE_POLICY_NOW,
    FlightSegmentView,
    PaymentMethodView,
    ReservationView,
    UserView,
)
from tool_call_guard.core import StateUnavailable

# 이 구현체가 부르는 도구. 모두 τ²-bench 항공 도메인의 읽기(READ) 도구다.
READ_TOOLS_USED = frozenset({"get_user_details", "get_reservation_details", "get_flight_status"})

ToolCaller = Callable[[str, Mapping[str, Any]], Any]


class NotFound(Exception):
    """call_tool이 "그런 항목이 없다"를 알릴 때 던진다."""


def _plain(value: Any) -> Any:
    """도구 결과를 보통 사전으로. pydantic 객체면 model_dump로 새 사전을 만든다 (DB 객체와 연결이 끊긴다)."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def user_view(data: Mapping[str, Any]) -> UserView:
    return UserView(
        user_id=data["user_id"],
        membership=data["membership"],
        payment_methods=tuple(
            PaymentMethodView(payment_id=pid, source=pm["source"], amount=pm.get("amount"))
            for pid, pm in sorted(data["payment_methods"].items())
        ),
    )


def reservation_view(data: Mapping[str, Any]) -> ReservationView:
    insurance = data["insurance"]
    if insurance not in ("yes", "no"):
        raise ValueError(f"예상하지 못한 insurance 값: {insurance!r}")
    return ReservationView(
        reservation_id=data["reservation_id"],
        user_id=data["user_id"],
        origin=data["origin"],
        destination=data["destination"],
        flight_type=data["flight_type"],
        cabin=data["cabin"],
        flights=tuple(
            FlightSegmentView(f["flight_number"], f["date"], f["origin"], f["destination"], f["price"])
            for f in data["flights"]
        ),
        passenger_count=len(data["passengers"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        total_baggages=data["total_baggages"],
        nonfree_baggages=data["nonfree_baggages"],
        insurance=insurance == "yes",
        status=data.get("status"),
    )


class ToolBackedAirlineState:
    """AirlineStateReader 구현체. 값을 기억하지 않고 조회할 때마다 도구를 부른다."""

    def __init__(self, call_tool: ToolCaller, now: datetime = AIRLINE_POLICY_NOW):
        self._call_tool = call_tool
        self._now = now

    def _call(self, name: str, arguments: Mapping[str, Any]) -> Any | None:
        if name not in READ_TOOLS_USED:
            raise ValueError(f"읽기 도구가 아니다: {name}")
        try:
            return _plain(self._call_tool(name, dict(arguments)))
        except NotFound:
            return None
        except Exception as e:
            raise StateUnavailable(f"{name}({dict(arguments)}) failed: {type(e).__name__}: {e}") from e

    def get_user(self, user_id: str) -> UserView | None:
        data = self._call("get_user_details", {"user_id": user_id})
        return None if data is None else user_view(data)

    def get_reservation(self, reservation_id: str) -> ReservationView | None:
        data = self._call("get_reservation_details", {"reservation_id": reservation_id})
        return None if data is None else reservation_view(data)

    def get_flight_status(self, flight_number: str, date: str) -> str | None:
        data = self._call("get_flight_status", {"flight_number": flight_number, "date": date})
        if data is not None and not isinstance(data, str):
            raise ValueError(f"get_flight_status가 문자열이 아닌 값을 돌려줬다: {data!r}")
        return data

    def now(self) -> datetime:
        # 정책 문서 3줄의 고정 시각. 도구로 읽지 않는다.
        return self._now
