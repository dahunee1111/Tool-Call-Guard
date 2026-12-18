"""ToolBackedAirlineState 단위 테스트. τ²-bench 없이 가짜 call_tool로 확인한다."""

import dataclasses
from datetime import datetime

import pytest

from tool_call_guard.airline.state import AIRLINE_POLICY_NOW, AirlineStateReader
from tool_call_guard.airline.tool_backed import READ_TOOLS_USED, NotFound, ToolBackedAirlineState
from tool_call_guard.core import StateUnavailable

RESERVATION = {
    "reservation_id": "RES001",
    "user_id": "user_1",
    "origin": "JFK",
    "destination": "LAX",
    "flight_type": "round_trip",
    "cabin": "economy",
    "flights": [
        {"flight_number": "HAT001", "origin": "JFK", "destination": "LAX", "date": "2024-05-20", "price": 200},
        {"flight_number": "HAT002", "origin": "LAX", "destination": "JFK", "date": "2024-05-25", "price": 210},
    ],
    "passengers": [{"first_name": "A", "last_name": "B", "dob": "1990-01-01"}] * 2,
    "payment_history": [{"payment_id": "credit_card_1", "amount": 820}],
    "created_at": "2024-05-01T10:00:00",
    "total_baggages": 2,
    "nonfree_baggages": 0,
    "insurance": "yes",
    "status": None,
}
USER = {
    "user_id": "user_1",
    "membership": "gold",
    "payment_methods": {
        "gift_card_1": {"source": "gift_card", "id": "gift_card_1", "amount": 50.0},
        "credit_card_1": {"source": "credit_card", "id": "credit_card_1", "brand": "visa", "last_four": "1234"},
    },
}


class FakeTools:
    def __init__(self, data=None, error=None):
        self.data = data if data is not None else {
            ("get_reservation_details", "RES001"): RESERVATION,
            ("get_user_details", "user_1"): USER,
            ("get_flight_status", "HAT001", "2024-05-20"): "available",
        }
        self.error = error
        self.calls = []

    def __call__(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if self.error:
            raise self.error
        key = (name, *arguments.values())
        if key not in self.data:
            raise NotFound(str(key))
        return self.data[key]


class PydanticLike:
    """model_dump가 있는 객체 (τ²-bench가 돌려주는 DB 객체 흉내)."""

    def __init__(self, data):
        self.data = data

    def model_dump(self, mode="python"):
        import copy

        return copy.deepcopy(self.data)


def test_satisfies_reader_interface():
    assert isinstance(ToolBackedAirlineState(FakeTools()), AirlineStateReader)


def test_reservation_converted_to_view():
    res = ToolBackedAirlineState(FakeTools()).get_reservation("RES001")
    assert res.cabin == "economy" and res.flight_type == "round_trip"
    assert res.passenger_count == 2
    assert res.insurance is True
    assert res.created_at == datetime(2024, 5, 1, 10, 0, 0)
    assert [f.flight_number for f in res.flights] == ["HAT001", "HAT002"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        res.cabin = "business"


def test_user_converted_to_view_with_sorted_payments():
    user = ToolBackedAirlineState(FakeTools()).get_user("user_1")
    assert user.membership == "gold"
    assert [p.payment_id for p in user.payment_methods] == ["credit_card_1", "gift_card_1"]
    assert user.payment("gift_card_1").amount == 50.0
    assert user.payment("credit_card_1").amount is None


def test_flight_status_and_fixed_now():
    state = ToolBackedAirlineState(FakeTools())
    assert state.get_flight_status("HAT001", "2024-05-20") == "available"
    assert state.now() == AIRLINE_POLICY_NOW


def test_not_found_becomes_none():
    state = ToolBackedAirlineState(FakeTools())
    assert state.get_reservation("NOPE") is None
    assert state.get_user("nobody") is None
    assert state.get_flight_status("HAT999", "2024-05-20") is None


def test_tool_failure_becomes_state_unavailable():
    state = ToolBackedAirlineState(FakeTools(error=ConnectionError("backend down")))
    with pytest.raises(StateUnavailable, match="backend down"):
        state.get_reservation("RES001")


def test_conversion_bug_is_not_hidden_as_state_unavailable():
    broken = dict(RESERVATION, insurance="maybe")
    state = ToolBackedAirlineState(FakeTools({("get_reservation_details", "RES001"): broken}))
    with pytest.raises(ValueError, match="insurance"):
        state.get_reservation("RES001")
    missing_key = {k: v for k, v in RESERVATION.items() if k != "cabin"}
    state = ToolBackedAirlineState(FakeTools({("get_reservation_details", "RES001"): missing_key}))
    with pytest.raises(KeyError):
        state.get_reservation("RES001")


def test_view_is_detached_from_source_object():
    source = PydanticLike(dict(RESERVATION, flights=[dict(f) for f in RESERVATION["flights"]]))
    state = ToolBackedAirlineState(FakeTools({("get_reservation_details", "RES001"): source}))
    view = state.get_reservation("RES001")
    source.data["cabin"] = "business"
    source.data["flights"][0]["price"] = 999
    assert view.cabin == "economy"
    assert view.flights[0].price == 200


def test_only_read_tools_are_called_and_nothing_is_cached():
    tools = FakeTools()
    state = ToolBackedAirlineState(tools)
    state.get_reservation("RES001")
    state.get_reservation("RES001")
    state.get_user("user_1")
    state.get_flight_status("HAT001", "2024-05-20")
    names = [name for name, _ in tools.calls]
    assert names.count("get_reservation_details") == 2  # 기억하지 않고 매번 읽는다
    assert set(names) <= READ_TOOLS_USED


def test_tool_failure_through_registry_depends_on_policy():
    """실제 상태 읽기 구현체의 실패가 측정 모드에서는 실행 중단, 서버 모드에서는 판정 불가가 된다."""
    from tests.fakes import CabinGate
    from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
    from tool_call_guard.core import (
        GateRegistry,
        StateFailurePolicy,
        StateReadFailure,
        ToolCall,
        UndecidableSource,
    )

    call = ToolCall("update_reservation_flights", {"reservation_id": "RES001"})
    state = ToolBackedAirlineState(FakeTools(error=ConnectionError("backend down")))

    measurement = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    measurement.register(CabinGate())
    with pytest.raises(StateReadFailure, match="backend down"):
        measurement.evaluate(call, state)

    server = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    server.register(CabinGate())
    decision = server.evaluate(call, state)
    assert not decision.blocked
    assert decision.results[0].undecidable_source is UndecidableSource.STATE_UNAVAILABLE
