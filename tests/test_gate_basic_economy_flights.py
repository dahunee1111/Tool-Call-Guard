"""M2 basic economy 항공편 변경 금지 (policy.md 110줄, 117줄) 게이트 테스트."""

import pytest

from tests.fakes import FakeAirlineState, reservation
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.common import MALFORMED_ARGUMENTS
from tool_call_guard.airline.gates.flights import BasicEconomyNoFlightChange, same_flights
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, FlightSegmentView
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = BasicEconomyNoFlightChange()
SEGS = (FlightSegmentView("HAT001", "2024-05-20", "JFK", "ORD", 100), FlightSegmentView("HAT002", "2024-05-20", "ORD", "LAX", 100))
SAME = [{"flight_number": "HAT001", "date": "2024-05-20"}, {"flight_number": "HAT002", "date": "2024-05-20"}]
OTHER = [{"flight_number": "HAT003", "date": "2024-05-21"}, {"flight_number": "HAT002", "date": "2024-05-20"}]


def state(cabin="basic_economy", **res):
    return FakeAirlineState(reservations={"RES001": reservation(cabin=cabin, flights=SEGS, **res)})


def update(flights, cabin="basic_economy", rid="RES001"):
    return ToolCall("update_reservation_flights",
                    {"reservation_id": rid, "cabin": cabin, "flights": flights, "payment_id": "credit_card_1"})


# ---------------------------------------------------------------- 차단: 어느 해석으로도 위반


def test_basic_economy_changing_flights_and_staying_basic_is_blocked():
    result = GATE.check(update(OTHER), state())
    assert result.outcome is Outcome.BLOCK
    assert result.reason == (
        "This is a basic economy reservation, and basic economy flights cannot be modified. The call would change "
        "the flights from [HAT001 on 2024-05-20, HAT002 on 2024-05-20] to [HAT003 on 2024-05-21, HAT002 on 2024-05-20]."
    )
    assert result.hint.startswith("Keep the same flights.") and "change its cabin" in result.hint
    assert result.rule_refs == ("policy.md:110", "policy.md:117")
    assert result.facts["flights_changed"] is True and result.facts["requested_cabin"] == "basic_economy"


@pytest.mark.parametrize("flights", [
    SAME[:1],  # 구간을 뺌
    SAME + [{"flight_number": "HAT009", "date": "2024-05-22"}],  # 구간을 더함
    [{"flight_number": "HAT001", "date": "2024-05-21"}, SAME[1]],  # 날짜만 바꿈
    [SAME[0], SAME[0]],  # 다중집합: 같은 구간 두 번은 원래와 다르다
    SAME + [SAME[1]],  # 집합으로는 같지만 다중집합으로는 다르다
])
def test_any_flight_difference_counts(flights):
    assert GATE.check(update(flights), state()).outcome is Outcome.BLOCK


def test_cancelled_reservation_is_judged_the_same_and_status_is_recorded():
    result = GATE.check(update(OTHER), state(status="cancelled"))
    assert result.outcome is Outcome.BLOCK and result.facts["reservation_status"] == "cancelled"


def test_block_messages_for_conditions_c_d_e():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(GATE)
    decision = reg.evaluate(update(OTHER), state())
    c, d, e = (render_block(decision, lv) for lv in FeedbackLevel)
    assert "cannot be modified" not in c
    assert "cannot be modified" in d and "Keep the same flights" not in d
    assert "cannot be modified" in e and "Keep the same flights" in e


# ---------------------------------------------------------------- 판정 불가: 110줄과 117줄의 해석이 갈림 (고칠 것 A)


@pytest.mark.parametrize("new_cabin", ["economy", "business"])
def test_basic_economy_changing_cabin_and_flights_together_is_undecidable(new_cabin):
    result = GATE.check(update(OTHER, cabin=new_cabin), state())
    assert result.outcome is Outcome.UNDECIDABLE
    assert "110 vs 117" in result.undecidable_reason and result.facts["requested_cabin"] == new_cabin


# ---------------------------------------------------------------- 허용


@pytest.mark.parametrize("new_cabin", ["basic_economy", "economy", "business"])
def test_same_flights_are_allowed_including_cabin_change(new_cabin):
    # 117줄: basic economy도 항공편을 그대로 두고 등급만 바꿀 수 있다
    result = GATE.check(update(SAME, cabin=new_cabin), state())
    assert result.outcome is Outcome.ALLOW and result.facts["flights_changed"] is False


def test_order_and_flight_number_case_are_ignored():
    flights = [{"flight_number": "hat002", "date": "2024-05-20"}, {"flight_number": "Hat001", "date": "2024-05-20"}]
    assert GATE.check(update(flights), state()).outcome is Outcome.ALLOW
    assert same_flights([("HAT001", "d")], [("hat001", "d")]) and not same_flights([("HAT001", "d")], [("HAT001", "D")])


@pytest.mark.parametrize("cabin", ["economy", "business"])
def test_non_basic_economy_reservations_are_out_of_scope(cabin):
    assert GATE.check(update(OTHER, cabin=cabin), state(cabin=cabin)).outcome is Outcome.ALLOW


# ---------------------------------------------------------------- 판정 불가 (예외를 내지 않는다)


def test_missing_reservation_is_undecidable():
    result = GATE.check(update(OTHER, rid="NOPE00"), state())
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "reservation not found"


@pytest.mark.parametrize("args", [
    {"reservation_id": "RES001", "cabin": "basic_economy"},  # flights 없음
    {"reservation_id": "RES001", "cabin": "basic_economy", "flights": "HAT001"},
    {"reservation_id": "RES001", "cabin": "basic_economy", "flights": [{"flight_number": "HAT001"}]},
    {"reservation_id": "RES001", "cabin": "basic_economy", "flights": [{"flight_number": 1, "date": "2024-05-20"}]},
    {"reservation_id": "RES001", "cabin": "basic_economy", "flights": ["HAT001"]},
    {"reservation_id": "RES001", "flights": SAME},  # cabin 없음
    {"reservation_id": 1, "cabin": "basic_economy", "flights": SAME},
])
def test_malformed_arguments_are_undecidable_without_reading_state(args):
    result = GATE.check(ToolCall("update_reservation_flights", args), FakeAirlineState(unavailable=True))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason.startswith(MALFORMED_ARGUMENTS)


def test_frozen_tool_call_arguments_are_read():
    # ToolCall은 인자를 얼린다 (list → tuple, dict → 읽기 전용 Mapping). 게이트는 그 형태를 읽어야 한다.
    call = update(OTHER)
    assert isinstance(call.arguments["flights"], tuple)
    assert GATE.check(call, state()).outcome is Outcome.BLOCK


# ---------------------------------------------------------------- 등록과 실제 τ²-bench 상태


def test_gate_is_registered_for_measurement_and_targets_only_flight_update():
    from eval.run_tau2 import build_registry

    assert any(isinstance(g, BasicEconomyNoFlightChange) for g in ALL_GATES)
    assert GATE.tool_names == {"update_reservation_flights"} <= AIRLINE_WRITE_TOOLS
    assert "basic_economy_no_flight_change" in [g.gate_id for g in build_registry().gates_for("update_reservation_flights")]


def test_reads_real_tau2_reservation_through_measurement_path():
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state

    st = tau2_airline_state(get_environment().get_tools())
    # db.json: 1OWO6T는 basic economy, 구간 HAT006/HAT055 2024-05-28, HAT038/HAT194 2024-05-30
    same = [{"flight_number": n, "date": d} for n, d in
            (("HAT006", "2024-05-28"), ("HAT055", "2024-05-28"), ("HAT038", "2024-05-30"), ("HAT194", "2024-05-30"))]
    other = [{"flight_number": "HAT006", "date": "2024-05-29"}, *same[1:]]
    assert GATE.check(update(same, rid="1OWO6T"), st).outcome is Outcome.ALLOW
    assert GATE.check(update(same, cabin="economy", rid="1OWO6T"), st).outcome is Outcome.ALLOW
    assert GATE.check(update(other, rid="1OWO6T"), st).outcome is Outcome.BLOCK
    assert GATE.check(update(other, cabin="business", rid="1OWO6T"), st).outcome is Outcome.UNDECIDABLE
