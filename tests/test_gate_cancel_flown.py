"""X3 비행한 구간이 있으면 취소 금지 (policy.md 141줄) 게이트 테스트."""

import pytest

from tests.fakes import FakeAirlineState, reservation
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.cancel import CancelNoFlownSegment
from tool_call_guard.airline.gates.segments import FLOWN_STATUSES, SegmentStatus
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, FlightSegmentView
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = CancelNoFlownSegment()
OUT = FlightSegmentView("HAT001", "2024-05-14", "JFK", "LAX", 200)
BACK = FlightSegmentView("HAT002", "2024-05-20", "LAX", "JFK", 200)


def state_with(out_status, back_status, **res):
    statuses = {}
    if out_status is not None:
        statuses[("HAT001", "2024-05-14")] = out_status
    if back_status is not None:
        statuses[("HAT002", "2024-05-20")] = back_status
    return FakeAirlineState(
        reservations={"RES001": reservation(flights=(OUT, BACK), flight_type="round_trip", **res)},
        flight_statuses=statuses,
    )


def cancel(rid="RES001"):
    return ToolCall("cancel_reservation", {"reservation_id": rid})


# ---------------------------------------------------------------- 허용: 비행하지 않은 상태


@pytest.mark.parametrize("out_status", ["available", "on time", "delayed", "cancelled"])
def test_not_flown_statuses_are_allowed(out_status):
    result = GATE.check(cancel(), state_with(out_status, "available"))
    assert result.outcome is Outcome.ALLOW
    assert result.facts["segments"][0] == {"flight_number": "HAT001", "date": "2024-05-14", "status": out_status}


def test_flown_statuses_are_exactly_flying_and_landed():
    assert FLOWN_STATUSES == {"flying", "landed"}
    assert not SegmentStatus("HAT018", "2024-05-11", "delayed").flown  # 날짜가 지났어도 상태만 본다


# ---------------------------------------------------------------- 차단


@pytest.mark.parametrize("status", ["flying", "landed"])
def test_any_flown_segment_blocks(status):
    result = GATE.check(cancel(), state_with(status, "available"))
    assert result.outcome is Outcome.BLOCK
    assert result.reason == (f"Flight HAT001 on 2024-05-14 in this reservation has already been flown "
                             f"(status: {status}). A reservation with a flown segment cannot be cancelled.")
    assert "transferred to a human agent" in result.hint and result.rule_refs == ("policy.md:141",)


def test_second_segment_flown_also_blocks():
    result = GATE.check(cancel(), state_with("landed", "flying"))
    assert result.outcome is Outcome.BLOCK and "HAT001" in result.reason  # 이유에는 첫 비행 구간, facts에는 전부
    assert [s["status"] for s in result.facts["segments"]] == ["landed", "flying"]


def test_cancelled_reservation_is_judged_the_same_and_status_is_recorded():
    result = GATE.check(cancel(), state_with("landed", "available", status="cancelled"))
    assert result.outcome is Outcome.BLOCK and result.facts["reservation_status"] == "cancelled"


def test_block_messages_for_conditions_c_d_e():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(GATE)
    decision = reg.evaluate(cancel(), state_with("landed", "available"))
    c, d, e = (render_block(decision, lv) for lv in FeedbackLevel)
    assert "already been flown" not in c
    assert "already been flown" in d and "human agent" not in d
    assert "already been flown" in e and "human agent" in e


# ---------------------------------------------------------------- 일부 구간을 확인하지 못했을 때 (결정 7)


def test_unknown_segment_with_another_flown_segment_blocks():
    assert GATE.check(cancel(), state_with(None, "landed")).outcome is Outcome.BLOCK


def test_unknown_segment_without_flown_segment_is_undecidable():
    result = GATE.check(cancel(), state_with(None, "available"))
    assert result.outcome is Outcome.UNDECIDABLE
    assert result.facts["segments"][0]["status"] is None


# ---------------------------------------------------------------- 판정 불가 (예외를 내지 않는다)


def test_missing_reservation_is_undecidable():
    result = GATE.check(cancel("NOPE00"), state_with("landed", "landed"))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "reservation not found"


@pytest.mark.parametrize("args", [{}, {"reservation_id": 123}, {"reservation_id": None}])
def test_malformed_arguments_are_undecidable_without_reading_state(args):
    result = GATE.check(ToolCall("cancel_reservation", args), FakeAirlineState(unavailable=True))
    assert result.outcome is Outcome.UNDECIDABLE


def test_reservation_without_segments_is_allowed():
    state = FakeAirlineState(reservations={"RES001": reservation(flights=())})
    assert GATE.check(cancel(), state).outcome is Outcome.ALLOW


# ---------------------------------------------------------------- 등록과 실제 τ²-bench 상태


def test_gate_is_registered_for_measurement_and_targets_only_cancel():
    from eval.run_tau2 import build_registry

    assert any(isinstance(g, CancelNoFlownSegment) for g in ALL_GATES)
    assert GATE.tool_names == {"cancel_reservation"} <= AIRLINE_WRITE_TOOLS
    ids = [g.gate_id for g in build_registry().gates_for("cancel_reservation")]
    assert set(ids) == {"cancel_no_flown_segment", "cancel_eligibility"}


@pytest.mark.parametrize("rid,expected", [
    ("I6M8JQ", Outcome.BLOCK),  # db.json: 모든 구간이 flying 또는 landed
    ("MLPSXM", Outcome.BLOCK),  # 일부 구간만 비행
    ("4WQ150", Outcome.ALLOW),  # 모든 구간이 available
    ("4OG6T3", None),  # HAT018 2024-05-11 delayed를 포함 (아래에서 확인)
])
def test_reads_real_tau2_flight_statuses_through_measurement_path(rid, expected):
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state

    result = GATE.check(cancel(rid), tau2_airline_state(get_environment().get_tools()))
    if expected is not None:
        assert result.outcome is expected
        return
    hat018 = [s for s in result.facts["segments"] if (s["flight_number"], s["date"]) == ("HAT018", "2024-05-11")]
    assert hat018 == [{"flight_number": "HAT018", "date": "2024-05-11", "status": "delayed"}]
    others_flown = any(s["status"] in FLOWN_STATUSES for s in result.facts["segments"] if s not in hat018)
    assert result.outcome is (Outcome.BLOCK if others_flown else Outcome.ALLOW)
