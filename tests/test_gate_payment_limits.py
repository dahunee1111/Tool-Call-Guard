"""B6 결제 수단 개수 (policy.md 78줄) 게이트 테스트."""

import pytest

from tests.fakes import FakeAirlineState
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.gates.booking import PaymentMethodLimits
from tool_call_guard.airline.gates.common import MALFORMED_ARGUMENTS
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, PaymentMethodView, UserView
from tool_call_guard.core import GateRegistry, Outcome, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block

GATE = PaymentMethodLimits()
PROFILE = (
    PaymentMethodView("certificate_1", "certificate", 100.0),
    PaymentMethodView("certificate_2", "certificate", 50.0),
    PaymentMethodView("credit_card_1", "credit_card"),
    PaymentMethodView("credit_card_2", "credit_card"),
    *(PaymentMethodView(f"gift_card_{i}", "gift_card", 30.0) for i in range(1, 6)),
)
STATE = FakeAirlineState(users={"user_1": UserView("user_1", "gold", PROFILE)})


def book(*payment_ids, user_id="user_1"):
    return ToolCall("book_reservation", {
        "user_id": user_id, "origin": "JFK", "destination": "LAX", "flight_type": "one_way", "cabin": "economy",
        "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}],
        "passengers": [{"first_name": "A", "last_name": "B", "dob": "1990-01-01"}],
        "payment_methods": [{"payment_id": pid, "amount": 10} for pid in payment_ids],
        "total_baggages": 0, "nonfree_baggages": 0, "insurance": "no",
    })


# ---------------------------------------------------------------- 차단


@pytest.mark.parametrize("ids,reason", [
    (("certificate_1", "certificate_2"),
     "This booking uses 2 different travel certificates (certificate_1, certificate_2), but a reservation can use at most 1 travel certificate."),
    (("credit_card_1", "credit_card_2"),
     "This booking uses 2 different credit cards (credit_card_1, credit_card_2), but a reservation can use at most 1 credit card."),
    (("gift_card_1", "gift_card_2", "gift_card_3", "gift_card_4"),
     "This booking uses 4 different gift cards (gift_card_1, gift_card_2, gift_card_3, gift_card_4), but a reservation can use at most 3 gift cards."),
])
def test_over_the_limit_is_blocked(ids, reason):
    result = GATE.check(book(*ids), STATE)
    assert result.outcome is Outcome.BLOCK and result.reason == reason and result.rule_refs == ("policy.md:78",)
    assert result.hint.startswith("Per policy, a reservation can use at most one travel certificate")


def test_violation_found_among_known_ids_blocks_even_with_unknown_or_duplicated_ids():
    assert GATE.check(book("credit_card_1", "credit_card_2", "nope_1"), STATE).outcome is Outcome.BLOCK
    assert GATE.check(book("credit_card_1", "credit_card_2", "credit_card_1"), STATE).outcome is Outcome.BLOCK


def test_block_messages_for_conditions_c_d_e():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    reg.register(GATE)
    decision = reg.evaluate(book("credit_card_1", "credit_card_2"), STATE)
    c, d, e = (render_block(decision, lv) for lv in FeedbackLevel)
    assert "2 different credit cards" not in c
    assert "2 different credit cards" in d and "Change the payment methods" not in d
    assert "2 different credit cards" in e and "Change the payment methods" in e


# ---------------------------------------------------------------- 허용


@pytest.mark.parametrize("ids", [
    ("credit_card_1",),
    ("certificate_1", "credit_card_1", "gift_card_1", "gift_card_2", "gift_card_3"),  # 모든 종류가 최대치
    ("gift_card_3", "certificate_2", "gift_card_1", "credit_card_2"),  # 순서는 상관없다
])
def test_within_the_limits_is_allowed(ids):
    result = GATE.check(book(*ids), STATE)
    assert result.outcome is Outcome.ALLOW


def test_counts_use_the_profile_source_not_the_id_prefix():
    # ID 이름이 아니라 프로필의 source로 센다
    st = FakeAirlineState(users={"user_1": UserView("user_1", "gold", (
        PaymentMethodView("card_a", "credit_card"), PaymentMethodView("credit_card_b", "gift_card", 10.0)))})
    assert GATE.check(book("card_a", "credit_card_b"), st).outcome is Outcome.ALLOW
    result = GATE.check(book("card_a", "credit_card_b"), st)
    assert dict(result.facts["distinct_counts"]) == {"credit_card": 1, "gift_card": 1}


# ---------------------------------------------------------------- 판정 불가


def test_unknown_id_without_a_confirmed_violation_is_undecidable():
    result = GATE.check(book("credit_card_1", "nope_1"), STATE)
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "some payment methods are not in the user profile"
    assert list(result.facts["unknown_payment_ids"]) == ["nope_1"]


# ---------------------------------------------------------------- 같은 ID가 두 번 이상: 두 방식으로 센다


@pytest.mark.parametrize("ids,outcome", [
    # 서로 다른 수단 수로 위반: 차단
    (("credit_card_1", "credit_card_2", "credit_card_1"), Outcome.BLOCK),
    # 항목 수로 세어도 위반 아님: 허용
    (("gift_card_1", "gift_card_1"), Outcome.ALLOW),
    (("gift_card_1", "gift_card_1", "gift_card_2"), Outcome.ALLOW),
    # 서로 다른 수단 수로는 아니고 항목 수로만 위반: 판정 불가
    (("credit_card_1", "credit_card_1"), Outcome.UNDECIDABLE),
    (("certificate_1", "certificate_1"), Outcome.UNDECIDABLE),
    (("gift_card_1", "gift_card_2", "gift_card_3", "gift_card_3"), Outcome.UNDECIDABLE),
])
def test_duplicated_ids_are_judged_by_both_counting_methods(ids, outcome):
    result = GATE.check(book(*ids), STATE)
    assert result.outcome is outcome
    if outcome is Outcome.UNDECIDABLE:
        assert result.undecidable_reason == "over the limit only when the same payment method is counted once per entry"


def test_facts_keep_both_counts():
    result = GATE.check(book("gift_card_1", "gift_card_1", "credit_card_1"), STATE)
    assert dict(result.facts["distinct_counts"]) == {"gift_card": 1, "credit_card": 1}
    assert dict(result.facts["entry_counts"]) == {"gift_card": 2, "credit_card": 1}
    assert list(result.facts["duplicated_payment_ids"]) == ["gift_card_1"]


def test_missing_user_is_undecidable():
    result = GATE.check(book("credit_card_1", user_id="nobody"), STATE)
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason == "user not found"


@pytest.mark.parametrize("args", [
    {"payment_methods": [{"payment_id": "credit_card_1"}]},  # user_id 없음
    {"user_id": 1, "payment_methods": [{"payment_id": "credit_card_1"}]},
    {"user_id": "user_1"},  # payment_methods 없음
    {"user_id": "user_1", "payment_methods": "credit_card_1"},
    {"user_id": "user_1", "payment_methods": ["credit_card_1"]},
    {"user_id": "user_1", "payment_methods": [{"amount": 10}]},
    {"user_id": "user_1", "payment_methods": [{"payment_id": 7}]},
])
def test_malformed_arguments_are_undecidable_without_reading_state(args):
    result = GATE.check(ToolCall("book_reservation", args), FakeAirlineState(unavailable=True))
    assert result.outcome is Outcome.UNDECIDABLE and result.undecidable_reason.startswith(MALFORMED_ARGUMENTS)


def test_frozen_tool_call_arguments_are_read():
    call = book("credit_card_1", "credit_card_2")
    assert isinstance(call.arguments["payment_methods"], tuple)  # ToolCall이 목록을 얼린다
    assert GATE.check(call, STATE).outcome is Outcome.BLOCK


# ---------------------------------------------------------------- 등록과 실제 τ²-bench 상태


def test_gate_is_registered_for_measurement_and_targets_only_booking():
    from eval.run_tau2 import build_registry

    assert any(isinstance(g, PaymentMethodLimits) for g in ALL_GATES)
    assert GATE.tool_names == {"book_reservation"} <= AIRLINE_WRITE_TOOLS
    ids = [g.gate_id for g in build_registry().gates_for("book_reservation")]
    assert set(ids) == {"payment_method_limits", "passenger_limit"}


@pytest.mark.parametrize("user_id,ids,expected", [
    ("aarav_ahmed_6699", ("credit_card_4959530", "credit_card_9074831"), Outcome.BLOCK),
    ("aarav_ahmed_6699", ("credit_card_4959530", "certificate_9645872"), Outcome.ALLOW),
    ("aarav_lee_9671", ("certificate_1781158", "certificate_7025384"), Outcome.BLOCK),
    ("amelia_ito_8544", ("gift_card_1791920", "gift_card_4259408", "gift_card_5891189", "gift_card_7594049"), Outcome.BLOCK),
    ("amelia_ito_8544", ("gift_card_1791920", "gift_card_4259408", "gift_card_5891189", "credit_card_2540841"), Outcome.ALLOW),
])
def test_reads_real_tau2_profiles_through_measurement_path(user_id, ids, expected):
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state

    st = tau2_airline_state(get_environment().get_tools())
    assert GATE.check(book(*ids, user_id=user_id), st).outcome is expected
