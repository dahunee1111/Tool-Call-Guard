"""B3 탑승객 최대 5명 (policy.md 73줄) 게이트 테스트."""

import pytest

from tests.fakes import FakeAirlineState
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.booking import PassengerLimit
from tool_call_guard.airline.gates.common import MALFORMED_ARGUMENTS
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = PassengerLimit()
NO_STATE = FakeAirlineState(unavailable=True)  # 상태를 읽으면 StateUnavailable이 난다


def pax(i):
    return {"first_name": f"Name{i}", "last_name": "Doe", "dob": f"1990-01-{i + 1:02d}"}


def book(passengers):
    return ToolCall("book_reservation", {"user_id": "user_1", "passengers": passengers,
                                         "payment_methods": [{"payment_id": "credit_card_1", "amount": 1}]})


@pytest.mark.parametrize("n", [6, 7, 10])
def test_six_or_more_passengers_are_blocked_without_reading_state(n):
    result = GATE.check(book([pax(i) for i in range(n)]), NO_STATE)
    assert result.outcome is Outcome.BLOCK and result.rule_refs == ("policy.md:73",)
    assert result.reason == f"This booking has {n} passengers, but a reservation can have at most five passengers."
    assert result.hint == "Per policy, each reservation can have at most five passengers."


@pytest.mark.parametrize("n", [1, 4, 5])
def test_up_to_five_passengers_are_allowed(n):
    result = GATE.check(book([pax(i) for i in range(n)]), NO_STATE)
    assert result.outcome is Outcome.ALLOW and result.facts["passenger_entries"] == n


def test_zero_passengers_is_not_this_gates_concern():
    assert GATE.check(book([]), NO_STATE).outcome is Outcome.ALLOW


def test_identical_entries_over_five_but_five_distinct_is_undecidable():
    result = GATE.check(book([pax(i) for i in range(5)] + [pax(0)]), NO_STATE)
    assert result.outcome is Outcome.UNDECIDABLE
    assert (result.facts["passenger_entries"], result.facts["distinct_passengers"]) == (6, 5)


def test_six_distinct_with_a_duplicate_is_blocked():
    assert GATE.check(book([pax(i) for i in range(6)] + [pax(0)]), NO_STATE).outcome is Outcome.BLOCK


def test_passengers_differing_in_any_field_are_distinct():
    six = [pax(0) for _ in range(6)]
    for i, p in enumerate(six):
        p["dob"] = f"2000-01-{i + 1:02d}"  # 이름이 같아도 생년월일이 다르면 다른 탑승객
    assert GATE.check(book(six), NO_STATE).outcome is Outcome.BLOCK


@pytest.mark.parametrize("passengers", [None, "six", 6, [pax(0), "Name1 Doe"], [[1, 2]]])
def test_malformed_passengers_are_undecidable(passengers):
    args = {"user_id": "user_1"} if passengers is None else {"user_id": "user_1", "passengers": passengers}
    result = GATE.check(ToolCall("book_reservation", args), NO_STATE)
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason.startswith(MALFORMED_ARGUMENTS)


def test_frozen_tool_call_arguments_are_read():
    call = book([pax(i) for i in range(6)])
    assert isinstance(call.arguments["passengers"], tuple)
    assert GATE.check(call, NO_STATE).outcome is Outcome.BLOCK


def test_block_messages_for_conditions_c_d_e():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(GATE)
    decision = reg.evaluate(book([pax(i) for i in range(6)]), NO_STATE)
    c, d, e = (render_block(decision, lv) for lv in FeedbackLevel)
    assert "6 passengers" not in c
    assert "6 passengers" in d and "Per policy" not in d
    assert "6 passengers" in e and "Per policy" in e


def test_gate_is_registered_for_measurement_and_targets_only_booking():
    from eval.run_tau2 import build_registry

    assert any(isinstance(g, PassengerLimit) for g in ALL_GATES)
    assert GATE.tool_names == {"book_reservation"} <= AIRLINE_WRITE_TOOLS
    assert set(g.gate_id for g in build_registry().gates_for("book_reservation")) == {"payment_method_limits", "passenger_limit"}


def test_passenger_update_cannot_grow_the_count_so_only_booking_is_checked():
    # update_reservation_passengers는 인원 변경을 도구가 막는다 (tools.py:785-786)
    from tau2.domains.airline.environment import get_environment

    env = get_environment()
    with pytest.raises(Exception, match="Number of passengers does not match"):
        env.tools.update_reservation_passengers("4WQ150", [pax(i) for i in range(6)])
