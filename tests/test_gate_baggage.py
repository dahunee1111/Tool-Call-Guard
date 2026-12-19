"""G1 수하물 감소 금지 (policy.md 123줄) 게이트 테스트."""

import pytest

from tests.fakes import FakeAirlineState, reservation
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.baggage import BaggageNoRemoval
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = BaggageNoRemoval()


def state_with(total=3, **overrides):
    return FakeAirlineState(reservations={"RES001": reservation(total_baggages=total, **overrides)})


def call(total, rid="RES001", **extra):
    return ToolCall("update_reservation_baggages", {"reservation_id": rid, "total_baggages": total,
                                                    "nonfree_baggages": 0, "payment_id": "credit_card_1", **extra})


# ---------------------------------------------------------------- 허용


@pytest.mark.parametrize("total", [3, 4, 10])
def test_same_or_more_bags_is_allowed(total):
    result = GATE.check(call(total), state_with(3))
    assert result.outcome is Outcome.ALLOW
    assert result.facts["current_total_baggages"] == 3 and result.facts["requested_total_baggages"] == total


def test_zero_to_zero_is_allowed():
    assert GATE.check(call(0), state_with(0)).outcome is Outcome.ALLOW


# ---------------------------------------------------------------- 차단


@pytest.mark.parametrize("total", [0, 2])
def test_fewer_bags_is_blocked(total):
    result = GATE.check(call(total), state_with(3))
    assert result.outcome is Outcome.BLOCK
    assert result.reason == (f"Checked bags can be added but not removed. Reservation RES001 has 3 checked bags, "
                             f"and this call would set {total}.")
    assert result.hint.startswith("Keep total_baggages at 3 or more.")
    assert result.rule_refs == ("policy.md:123",)


def test_cancelled_reservation_is_judged_the_same_and_status_is_recorded():
    result = GATE.check(call(1), state_with(3, status="cancelled"))
    assert result.outcome is Outcome.BLOCK and result.facts["reservation_status"] == "cancelled"


def test_block_messages_for_conditions_c_d_e():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(GATE)
    decision = reg.evaluate(call(1), state_with(3))
    c = render_block(decision, FeedbackLevel.BLOCK_ONLY)
    d = render_block(decision, FeedbackLevel.WITH_REASON)
    e = render_block(decision, FeedbackLevel.WITH_HINT)
    assert "added but not removed" not in c
    assert "added but not removed" in d and "Keep total_baggages" not in d
    assert "added but not removed" in e and "Keep total_baggages at 3 or more" in e


# ---------------------------------------------------------------- 판정 불가 (예외를 내지 않는다)


def test_missing_reservation_is_undecidable():
    result = GATE.check(call(0, rid="NOPE00"), state_with(3))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "reservation not found"


@pytest.mark.parametrize("args", [
    {"reservation_id": "RES001"},  # total_baggages 없음
    {"reservation_id": "RES001", "total_baggages": "2"},
    {"reservation_id": "RES001", "total_baggages": 2.0},
    {"reservation_id": "RES001", "total_baggages": True},  # bool은 개수가 아니다
    {"reservation_id": "RES001", "total_baggages": -1},
    {"reservation_id": 123, "total_baggages": 0},
    {"total_baggages": 0},
])
def test_malformed_arguments_are_undecidable_without_reading_state(args):
    state = FakeAirlineState(unavailable=True)  # 읽으려 하면 StateUnavailable이 난다
    result = GATE.check(ToolCall("update_reservation_baggages", args), state)
    assert result.outcome is Outcome.UNDECIDABLE


# ---------------------------------------------------------------- 등록과 실제 τ²-bench 상태


def test_gate_is_registered_for_measurement_and_targets_only_baggage_tool():
    assert any(isinstance(g, BaggageNoRemoval) for g in ALL_GATES)
    assert GATE.tool_names == {"update_reservation_baggages"} <= AIRLINE_WRITE_TOOLS
    from eval.run_tau2 import build_registry
    assert [g.gate_id for g in build_registry().gates_for("update_reservation_baggages")] == ["baggage_no_removal"]
    reg = build_registry()
    for tool in AIRLINE_WRITE_TOOLS - {"update_reservation_baggages"}:
        assert not any(isinstance(g, BaggageNoRemoval) for g in reg.gates_for(tool))


def test_reads_real_tau2_reservation_through_measurement_path():
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state

    env = get_environment()
    state = tau2_airline_state(env.get_tools())
    assert GATE.check(call(4, rid="4WQ150"), state).outcome is Outcome.BLOCK  # db.json: 4WQ150은 수하물 5개
    assert GATE.check(call(5, rid="4WQ150"), state).outcome is Outcome.ALLOW
    # 수하물을 늘린 뒤에는 새 개수 기준으로 판정한다 (상태를 매번 다시 읽는다)
    env.make_tool_call("update_reservation_baggages", reservation_id="4WQ150", total_baggages=6,
                       nonfree_baggages=0, payment_id=_update_payment(env, "4WQ150"))
    assert GATE.check(call(5, rid="4WQ150"), state).outcome is Outcome.BLOCK


def _update_payment(env, rid):
    """변경 결제에 쓸 수 있는 수단 (바우처가 아닌 것, tools.py:231-232). 유료 개수가 그대로라 금액은 0이다."""
    db = env.tools.db
    user = db.users[db.reservations[rid].user_id]
    return next(pid for pid, pm in sorted(user.payment_methods.items()) if pm.source != "certificate")
