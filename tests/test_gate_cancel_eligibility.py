"""X4 취소 가능 조건 (policy.md 143-147줄) 게이트 테스트."""

from datetime import datetime, timedelta

import pytest

from tests.fakes import FakeAirlineState, reservation
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.cancel import CancelEligibility, CancelNoFlownSegment
from tool_call_guard.airline.gates.common import MALFORMED_ARGUMENTS
from tool_call_guard.airline.state import AIRLINE_POLICY_NOW, AIRLINE_WRITE_TOOLS, FlightSegmentView
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = CancelEligibility()
NOW = AIRLINE_POLICY_NOW  # 2024-05-15 15:00:00 (policy.md 3줄, EST)
OLD = NOW - timedelta(days=3)
OUT = FlightSegmentView("HAT001", "2024-05-18", "JFK", "LAX", 200)
BACK = FlightSegmentView("HAT002", "2024-05-20", "LAX", "JFK", 200)


def state(out="available", back="available", cabin="economy", created_at=OLD, insurance=False, **res):
    statuses = {k: v for k, v in ((("HAT001", "2024-05-18"), out), (("HAT002", "2024-05-20"), back)) if v is not None}
    return FakeAirlineState(
        reservations={"RES001": reservation(cabin=cabin, flights=(OUT, BACK), flight_type="round_trip",
                                            created_at=created_at, insurance=insurance, **res)},
        flight_statuses=statuses,
    )


def cancel(rid="RES001"):
    return ToolCall("cancel_reservation", {"reservation_id": rid})


def registry():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(CancelNoFlownSegment())
    reg.register(GATE)
    return reg


# ---------------------------------------------------------------- 차단: (a)(b)(c)가 모두 거짓이고 보험이 없다


@pytest.mark.parametrize("cabin", ["economy", "basic_economy"])
def test_no_condition_met_and_no_insurance_is_blocked(cabin):
    result = GATE.check(cancel(), state(cabin=cabin))
    assert result.outcome is Outcome.BLOCK
    assert result.reason == (
        "This reservation does not meet any condition for cancellation: it was booked at 2024-05-12 15:00:00, "
        "more than 24 hours ago; no flight in it has been cancelled by the airline; "
        f"the cabin is {cabin}, not business; and it has no travel insurance."
    )
    assert result.hint.startswith("Do not cancel.")
    assert result.facts["booked_within_24h"] is False and result.facts["hours_since_booking"] == 72.0


@pytest.mark.parametrize("status", ["available", "on time", "delayed"])
def test_not_cancelled_statuses_do_not_satisfy_b(status):
    assert GATE.check(cancel(), state(out=status, back=status)).outcome is Outcome.BLOCK


def test_one_second_past_24_hours_is_blocked():
    created = NOW - timedelta(hours=24, seconds=1)
    assert GATE.check(cancel(), state(created_at=created)).outcome is Outcome.BLOCK


def test_already_cancelled_reservation_is_judged_the_same_and_status_is_recorded():
    result = GATE.check(cancel(), state(status="cancelled"))
    assert result.outcome is Outcome.BLOCK and result.facts["reservation_status"] == "cancelled"


def test_block_messages_for_conditions_c_d_e():
    decision = registry().evaluate(cancel(), state())
    c, d, e = (render_block(decision, lv) for lv in FeedbackLevel)
    assert "does not meet any condition" not in c
    assert "does not meet any condition" in d and "Per policy" not in d
    assert "does not meet any condition" in e and "Per policy" in e


# ---------------------------------------------------------------- 허용: (a) 24시간 이내 (경계 포함)


@pytest.mark.parametrize("ago", [timedelta(hours=24), timedelta(hours=23, minutes=59), timedelta(0)])
def test_booked_within_24_hours_is_allowed_inclusive(ago):
    result = GATE.check(cancel(), state(created_at=NOW - ago))
    assert result.outcome is Outcome.ALLOW and result.facts["booked_within_24h"] is True


def test_booking_time_after_now_counts_as_within_24_hours():
    # "어느 해석으로도 위반일 때만 막는다": 지금보다 늦은 예약 시각을 24시간 밖으로 볼 근거가 없다
    assert GATE.check(cancel(), state(created_at=NOW + timedelta(hours=1))).outcome is Outcome.ALLOW


def test_a_and_c_are_decided_without_reading_flight_statuses():
    for st in (state(created_at=NOW - timedelta(hours=1)), state(cabin="business")):
        st.flight_statuses = {}  # 읽으면 상태가 없어 판정 불가가 될 것이다
        result = GATE.check(cancel(), st)
        assert result.outcome is Outcome.ALLOW and "segments" not in result.facts


# ---------------------------------------------------------------- 허용: (b) 구간 하나라도 결항, (c) business


@pytest.mark.parametrize("out,back", [("cancelled", "available"), ("available", "cancelled"), ("cancelled", "cancelled")])
def test_any_segment_cancelled_by_airline_is_allowed(out, back):
    assert GATE.check(cancel(), state(out=out, back=back)).outcome is Outcome.ALLOW


def test_business_is_allowed():
    assert GATE.check(cancel(), state(cabin="business")).outcome is Outcome.ALLOW


# ---------------------------------------------------------------- 비행한 구간: X3에 맡긴다 (고칠 것 B)


@pytest.mark.parametrize("status", ["flying", "landed"])
def test_flown_segment_is_left_to_x3(status):
    result = GATE.check(cancel(), state(out=status))
    assert result.outcome is Outcome.ALLOW and result.facts["deferred_to"] == "cancel_no_flown_segment"


@pytest.mark.parametrize("st,blocker", [
    (state(out="landed"), "cancel_no_flown_segment"),  # 비행했고 (a)(b)(c)도 거짓: X3만 막는다
    (state(out="landed", insurance=True), "cancel_no_flown_segment"),
    (state(), "cancel_eligibility"),  # 비행하지 않았고 조건 없음: X4만 막는다
])
def test_one_call_is_never_blocked_by_both_x3_and_x4(st, blocker):
    decision = registry().evaluate(cancel(), st)
    assert [r.gate_id for r in decision.blocking_results] == [blocker]


# ---------------------------------------------------------------- 판정 불가


def test_insurance_without_a_b_c_is_undecidable():
    result = GATE.check(cancel(), state(insurance=True))
    assert result.outcome is Outcome.UNDECIDABLE and "policy 147" in result.undecidable_reason


def test_unknown_segment_that_could_be_an_airline_cancellation_is_undecidable():
    result = GATE.check(cancel(), state(out=None))
    assert result.outcome is Outcome.UNDECIDABLE and "airline cancellation cannot be ruled out" in result.undecidable_reason


def test_unknown_segment_with_another_cancelled_segment_is_allowed():
    assert GATE.check(cancel(), state(out=None, back="cancelled")).outcome is Outcome.ALLOW


def test_missing_reservation_is_undecidable():
    result = GATE.check(cancel("NOPE00"), state())
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "reservation not found"


@pytest.mark.parametrize("args", [{}, {"reservation_id": 123}, {"reservation_id": None}])
def test_malformed_arguments_are_undecidable_without_reading_state(args):
    result = GATE.check(ToolCall("cancel_reservation", args), FakeAirlineState(unavailable=True))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason.startswith(MALFORMED_ARGUMENTS)


# ---------------------------------------------------------------- 등록과 실제 τ²-bench 상태


def test_gate_is_registered_for_measurement():
    from eval.run_tau2 import build_registry

    assert any(isinstance(g, CancelEligibility) for g in ALL_GATES)
    assert GATE.tool_names == {"cancel_reservation"} <= AIRLINE_WRITE_TOOLS
    ids = [g.gate_id for g in build_registry().gates_for("cancel_reservation")]
    assert set(ids) == {"cancel_no_flown_segment", "cancel_eligibility"}


@pytest.mark.parametrize("rid,expected,note", [
    ("VAAOXJ", Outcome.BLOCK, "economy, 207시간 전, 보험 없음, 구간 모두 available"),
    ("JEPRZB", Outcome.ALLOW, "(a) 2024-05-14T23:57:50 예약"),
    ("521ARH", Outcome.ALLOW, "(b) 구간 결항, economy, 보험 없음"),
    ("4WQ150", Outcome.ALLOW, "(c) business"),
    ("6NJYTZ", Outcome.ALLOW, "비행한 구간, X3에 맡김"),
    ("1OWO6T", Outcome.UNDECIDABLE, "basic economy, 보험 있음"),
])
def test_reads_real_tau2_state_through_measurement_path(rid, expected, note):
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state

    st = tau2_airline_state(get_environment().get_tools())
    assert GATE.check(cancel(rid), st).outcome is expected, note


def test_now_used_by_measurement_path_is_policy_time():
    assert NOW == datetime(2024, 5, 15, 15, 0, 0)
