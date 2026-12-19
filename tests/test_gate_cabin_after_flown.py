"""M5 비행한 구간이 있으면 좌석 등급 변경 금지 (policy.md 116줄) 게이트 테스트."""

import pytest

from tests.fakes import FakeAirlineState, reservation
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.common import MALFORMED_ARGUMENTS
from tool_call_guard.airline.gates.flights import NoCabinChangeAfterFlown
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, FlightSegmentView
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = NoCabinChangeAfterFlown()
OUT = FlightSegmentView("HAT001", "2024-05-14", "JFK", "LAX", 200)
BACK = FlightSegmentView("HAT002", "2024-05-20", "LAX", "JFK", 200)
FLIGHTS = [{"flight_number": "HAT001", "date": "2024-05-14"}, {"flight_number": "HAT002", "date": "2024-05-20"}]


def state(out_status, back_status="available", cabin="economy", **res):
    statuses = {k: v for k, v in ((("HAT001", "2024-05-14"), out_status), (("HAT002", "2024-05-20"), back_status))
                if v is not None}
    return FakeAirlineState(reservations={"RES001": reservation(cabin=cabin, flights=(OUT, BACK), **res)},
                            flight_statuses=statuses)


def update(cabin, rid="RES001", flights=FLIGHTS):
    return ToolCall("update_reservation_flights",
                    {"reservation_id": rid, "cabin": cabin, "flights": flights, "payment_id": "credit_card_1"})


# ---------------------------------------------------------------- 차단


@pytest.mark.parametrize("status", ["flying", "landed"])
def test_cabin_change_with_flown_segment_is_blocked(status):
    result = GATE.check(update("business"), state(status))
    assert result.outcome is Outcome.BLOCK
    assert result.reason == (f"Flight HAT001 on 2024-05-14 in this reservation has already been flown (status: {status}), "
                             "so the cabin cannot be changed. The call would change the cabin from economy to business.")
    assert result.hint == "Keep the cabin as economy." and result.rule_refs == ("policy.md:116",)


def test_downgrade_is_also_a_cabin_change():
    assert GATE.check(update("basic_economy"), state("landed")).outcome is Outcome.BLOCK


def test_flown_segment_is_judged_on_current_reservation_not_new_flights():
    # 새 flights 인자에서 비행한 구간을 빼도, 호출 전 예약에 비행한 구간이 있으면 막는다 ("any flight in the reservation")
    new = [{"flight_number": "HAT009", "date": "2024-05-25"}]
    assert GATE.check(update("business", flights=new), state("landed")).outcome is Outcome.BLOCK


def test_cancelled_reservation_is_judged_the_same_and_status_is_recorded():
    result = GATE.check(update("business"), state("landed", status="cancelled"))
    assert result.outcome is Outcome.BLOCK and result.facts["reservation_status"] == "cancelled"


def test_block_messages_for_conditions_c_d_e():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(GATE)
    decision = reg.evaluate(update("business"), state("landed"))
    c, d, e = (render_block(decision, lv) for lv in FeedbackLevel)
    assert "cabin cannot be changed" not in c
    assert "cabin cannot be changed" in d and "Keep the cabin" not in d
    assert "cabin cannot be changed" in e and "Keep the cabin as economy" in e


# ---------------------------------------------------------------- 허용


def test_same_cabin_is_allowed_without_reading_flight_statuses():
    st = state("landed")
    st.flight_statuses = {}  # 읽으면 상태가 없어 판정 불가가 될 것이다
    result = GATE.check(update("economy"), st)
    assert result.outcome is Outcome.ALLOW and "segments" not in result.facts


@pytest.mark.parametrize("status", ["available", "on time", "delayed", "cancelled"])
def test_cabin_change_without_flown_segment_is_allowed(status):
    assert GATE.check(update("business"), state(status)).outcome is Outcome.ALLOW


# ---------------------------------------------------------------- 일부 구간을 확인하지 못했을 때 (결정 7)


def test_unknown_segment_with_another_flown_segment_blocks():
    assert GATE.check(update("business"), state(None, "landed")).outcome is Outcome.BLOCK


def test_unknown_segment_without_flown_segment_is_undecidable():
    result = GATE.check(update("business"), state(None, "available"))
    assert result.outcome is Outcome.UNDECIDABLE and result.facts["segments"][0]["status"] is None


# ---------------------------------------------------------------- 판정 불가 (예외를 내지 않는다)


def test_missing_reservation_is_undecidable():
    result = GATE.check(update("business", rid="NOPE00"), state("landed"))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "reservation not found"


@pytest.mark.parametrize("args", [{"reservation_id": "RES001"}, {"reservation_id": "RES001", "cabin": 2},
                                  {"cabin": "business"}, {"reservation_id": None, "cabin": "business"}])
def test_malformed_arguments_are_undecidable_without_reading_state(args):
    result = GATE.check(ToolCall("update_reservation_flights", args), FakeAirlineState(unavailable=True))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason.startswith(MALFORMED_ARGUMENTS)


# ---------------------------------------------------------------- 등록과 실제 τ²-bench 상태


def test_gate_is_registered_for_measurement_alongside_m2():
    from eval.run_tau2 import build_registry

    assert any(isinstance(g, NoCabinChangeAfterFlown) for g in ALL_GATES)
    assert GATE.tool_names == {"update_reservation_flights"} <= AIRLINE_WRITE_TOOLS
    ids = [g.gate_id for g in build_registry().gates_for("update_reservation_flights")]
    assert set(ids) == {"basic_economy_no_flight_change", "no_cabin_change_after_flown"}


@pytest.mark.parametrize("rid,flights,new_cabin,expected", [
    ("I6M8JQ", [("HAT115", "2024-05-09"), ("HAT192", "2024-05-09")], "business", Outcome.BLOCK),  # 모든 구간 비행
    ("MLPSXM", [("HAT004", "2024-05-15"), ("HAT177", "2024-05-16")], "business", Outcome.BLOCK),  # 일부 구간 비행
    ("4WQ150", [("HAT170", "2024-05-22"), ("HAT022", "2024-05-26")], "economy", Outcome.ALLOW),  # 모두 available
    ("I6M8JQ", [("HAT115", "2024-05-09"), ("HAT192", "2024-05-09")], "economy", Outcome.ALLOW),  # 등급 그대로
])
def test_reads_real_tau2_flight_statuses_through_measurement_path(rid, flights, new_cabin, expected):
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state

    st = tau2_airline_state(get_environment().get_tools())
    args = [{"flight_number": n, "date": d} for n, d in flights]
    assert GATE.check(update(new_cabin, rid=rid, flights=args), st).outcome is expected
