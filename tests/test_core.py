import subprocess
import sys
from pathlib import Path

import pytest

from tests.fakes import BuggyGate, CabinGate, FakeAirlineState, FixedGate, reservation
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import (
    GateBugError,
    GateRegistry,
    GateResult,
    GateResultError,
    Outcome,
    RegistryError,
    StateFailurePolicy,
    StateReadFailure,
    StateUnavailable,
    ToolCall,
    UndecidableSource,
)

FLIGHT_CALL = ToolCall("update_reservation_flights", {"reservation_id": "RES001", "cabin": "economy", "flights": []}, "c1")


def registry(*gates, policy=StateFailurePolicy.UNDECIDABLE):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=policy)
    for g in gates:
        reg.register(g)
    return reg


def state(cabin="economy", **kwargs):
    return FakeAirlineState(reservations={"RES001": reservation(cabin=cabin)}, **kwargs)


# ------------------------------------------------ 판정 결과 형식


def test_block_requires_reason_and_hint():
    with pytest.raises(GateResultError):
        GateResult.block("g", ["policy.md:1"], reason="", hint="h")
    with pytest.raises(GateResultError):
        GateResult.block("g", ["policy.md:1"], reason="r", hint="")


def test_undecidable_requires_reason():
    with pytest.raises(GateResultError):
        GateResult.undecidable("g", ["policy.md:1"], why="")


def test_reason_and_hint_only_on_block():
    with pytest.raises(GateResultError):
        GateResult("g", Outcome.ALLOW, ("policy.md:1",), reason="r")


def test_result_and_call_are_read_only():
    result = GateResult.allow("g", ["policy.md:1"], facts={"cabin": "economy"})
    with pytest.raises(TypeError):
        result.facts["cabin"] = "business"
    call = ToolCall("cancel_reservation", {"reservation_id": "X"})
    with pytest.raises(TypeError):
        call.arguments["reservation_id"] = "Y"


def test_tool_call_copies_arguments():
    args = {"flights": [{"flight_number": "HAT001"}]}
    call = ToolCall("update_reservation_flights", args)
    args["flights"].append({"flight_number": "HAT999"})
    assert len(call.arguments["flights"]) == 1


NESTED_ARGS = {
    "reservation_id": "RES001",
    "cabin": "economy",
    "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}],
}


def test_nested_arguments_cannot_be_modified():
    call = ToolCall("update_reservation_flights", NESTED_ARGS)
    with pytest.raises(TypeError):
        call.arguments["flights"][0]["flight_number"] = "HAT999"  # 안쪽 사전
    with pytest.raises(AttributeError):
        call.arguments["flights"].append({"flight_number": "HAT999"})  # 안쪽 목록
    assert call.arguments["flights"][0]["flight_number"] == "HAT001"


class MutatingGate:
    """테스트 전용: 인자의 안쪽 값을 바꾸려 시도한다. swallow=True면 실패를 삼키고 허용한다."""

    version = 1
    tool_names = frozenset({"update_reservation_flights"})
    rule_refs = ("policy.md:0",)

    def __init__(self, gate_id, swallow):
        self.gate_id = gate_id
        self.swallow = swallow

    def check(self, call, state):
        try:
            call.arguments["flights"][0]["flight_number"] = "HAT999"
            call.arguments["flights"].append({"flight_number": "HAT998"})
        except (TypeError, AttributeError):
            if not self.swallow:
                raise
        return GateResult.allow(self.gate_id, self.rule_refs)


class SeeingGate:
    """테스트 전용: 자기가 본 인자를 기억한다."""

    version = 1
    tool_names = frozenset({"update_reservation_flights"})
    rule_refs = ("policy.md:0",)

    def __init__(self, gate_id):
        self.gate_id = gate_id
        self.seen = None

    def check(self, call, state):
        self.seen = [dict(f) for f in call.arguments["flights"]]
        return GateResult.allow(self.gate_id, self.rule_refs, facts={"flights": self.seen})


def test_gate_mutation_attempt_does_not_reach_next_gate_or_fingerprint():
    call = ToolCall("update_reservation_flights", NESTED_ARGS)
    before = call.fingerprint()
    seeing = SeeingGate("b_sees")  # gate_id 순서상 a_mutates 뒤에 돈다
    registry(MutatingGate("a_mutates", swallow=True), seeing).evaluate(call, state())
    assert seeing.seen == [{"flight_number": "HAT001", "date": "2024-05-20"}]
    assert call.fingerprint() == before


def test_gate_mutation_attempt_is_a_bug():
    with pytest.raises(GateBugError, match="a_mutates"):
        registry(MutatingGate("a_mutates", swallow=False)).evaluate(ToolCall("update_reservation_flights", NESTED_ARGS), state())


def test_caller_changes_after_creation_do_not_affect_call():
    args = {"flights": [{"flight_number": "HAT001"}]}
    call = ToolCall("update_reservation_flights", args)
    before = call.fingerprint()
    args["flights"][0]["flight_number"] = "HAT999"
    assert call.arguments["flights"][0]["flight_number"] == "HAT001"
    assert call.fingerprint() == before


def test_nested_facts_cannot_be_modified():
    source = {"segments": [{"flight_number": "HAT001", "status": "landed"}]}
    result = GateResult.allow("g", ["policy.md:1"], facts=source)
    with pytest.raises(TypeError):
        result.facts["segments"][0]["status"] = "available"
    with pytest.raises(AttributeError):
        result.facts["segments"].append({})
    source["segments"][0]["status"] = "available"  # 만든 뒤 원본을 바꿔도
    assert result.facts["segments"][0]["status"] == "landed"  # 결과는 그대로


def test_fingerprint_same_for_list_and_tuple_input():
    a = ToolCall("update_reservation_flights", {"flights": [{"flight_number": "HAT001"}]})
    b = ToolCall("update_reservation_flights", {"flights": ({"flight_number": "HAT001"},)})
    assert a.fingerprint() == b.fingerprint()


def test_fingerprint_ignores_key_order_and_call_id():
    a = ToolCall("cancel_reservation", {"reservation_id": "X", "reason": "r"}, "c1")
    b = ToolCall("cancel_reservation", {"reason": "r", "reservation_id": "X"}, "c2")
    c = ToolCall("cancel_reservation", {"reservation_id": "Y", "reason": "r"}, "c3")
    assert a.fingerprint() == b.fingerprint()
    assert a.fingerprint() != c.fingerprint()


# ------------------------------------------------ 등록기


def test_gate_cannot_be_registered_on_read_tool():
    with pytest.raises(RegistryError):
        registry(FixedGate("g", tool_names=frozenset({"get_reservation_details"})))


def test_duplicate_gate_id_is_rejected():
    with pytest.raises(RegistryError):
        registry(FixedGate("g"), FixedGate("g"))


def test_read_call_skips_gates():
    decision = registry(FixedGate("g", outcome="block")).evaluate(
        ToolCall("get_reservation_details", {"reservation_id": "RES001"}), state()
    )
    assert decision.checked is False
    assert decision.results == ()
    assert decision.blocked is False


def test_allow_case_with_state():
    decision = registry(CabinGate()).evaluate(FLIGHT_CALL, state(cabin="economy"))
    assert decision.checked and not decision.blocked
    assert decision.results[0].outcome is Outcome.ALLOW
    assert decision.results[0].facts == {"cabin": "economy"}


def test_block_case_with_state():
    decision = registry(CabinGate()).evaluate(FLIGHT_CALL, state(cabin="basic_economy"))
    assert decision.blocked
    assert [r.gate_id for r in decision.blocking_results] == ["test_cabin"]


def test_one_block_among_allows_blocks_the_call_and_all_reasons_kept():
    decision = registry(FixedGate("a"), FixedGate("b", outcome="block"), FixedGate("c", outcome="block")).evaluate(
        FLIGHT_CALL, state()
    )
    assert decision.blocked
    assert [r.gate_id for r in decision.results] == ["a", "b", "c"]  # gate_id 순서
    assert [r.reason for r in decision.blocking_results] == ["b reason", "c reason"]


def test_registry_requires_explicit_state_failure_policy():
    with pytest.raises(TypeError):
        GateRegistry(AIRLINE_WRITE_TOOLS)


def test_server_mode_state_unavailable_becomes_undecidable_and_allowed():
    decision = registry(CabinGate(), policy=StateFailurePolicy.UNDECIDABLE).evaluate(
        FLIGHT_CALL, state(unavailable=True)
    )
    assert not decision.blocked
    result = decision.results[0]
    assert result.outcome is Outcome.UNDECIDABLE
    assert result.undecidable_source is UndecidableSource.STATE_UNAVAILABLE
    assert "state unavailable" in result.undecidable_reason


def test_measurement_mode_state_unavailable_stops_the_run():
    reg = registry(CabinGate(), policy=StateFailurePolicy.RAISE)
    with pytest.raises(StateReadFailure, match="test_cabin"):
        reg.evaluate(FLIGHT_CALL, state(unavailable=True))
    assert issubclass(StateReadFailure, GateBugError)  # 우리 버그로 취급된다


def test_measurement_mode_normal_read_is_unaffected():
    decision = registry(CabinGate(), policy=StateFailurePolicy.RAISE).evaluate(FLIGHT_CALL, state(cabin="basic_economy"))
    assert decision.blocked


def test_missing_data_returns_undecidable_from_gate_in_both_modes():
    call = ToolCall("update_reservation_flights", {"reservation_id": "NOPE"})
    for policy in StateFailurePolicy:
        decision = registry(CabinGate(), policy=policy).evaluate(call, state())
        assert decision.undecidable_results and not decision.blocked
        assert decision.results[0].undecidable_source is UndecidableSource.GATE


class SwallowingGate:
    """테스트 전용: 상태 읽기 실패를 잡아 삼키고 스스로 판정 불가를 낸다 (하면 안 되는 일)."""

    gate_id = "test_swallow"
    version = 1
    tool_names = frozenset({"update_reservation_flights"})
    rule_refs = ("policy.md:0",)

    def check(self, call, state):
        try:
            state.get_reservation(call.arguments["reservation_id"])
        except StateUnavailable:
            return GateResult.undecidable(self.gate_id, self.rule_refs, why="could not read")
        return GateResult.allow(self.gate_id, self.rule_refs)


def test_gate_swallowing_state_unavailable_is_a_bug_in_both_modes():
    for policy in StateFailurePolicy:
        with pytest.raises(GateBugError, match="삼켰다"):
            registry(SwallowingGate(), policy=policy).evaluate(FLIGHT_CALL, state(unavailable=True))
    # 읽기가 성공하면 같은 게이트도 정상이다
    assert not registry(SwallowingGate(), policy=StateFailurePolicy.RAISE).evaluate(FLIGHT_CALL, state()).blocked


def test_gate_cannot_claim_state_unavailable_source():
    class Claiming(SwallowingGate):
        gate_id = "test_claim"

        def check(self, call, state):
            return GateResult(
                self.gate_id, Outcome.UNDECIDABLE, self.rule_refs,
                undecidable_reason="x", undecidable_source=UndecidableSource.STATE_UNAVAILABLE,
            )

    with pytest.raises(GateBugError, match="출처"):
        registry(Claiming()).evaluate(FLIGHT_CALL, state())


def test_undecidable_source_defaults_to_gate_and_only_on_undecidable():
    assert GateResult.undecidable("g", ["policy.md:1"], why="ambiguous").undecidable_source is UndecidableSource.GATE
    with pytest.raises(GateResultError):
        GateResult("g", Outcome.ALLOW, ("policy.md:1",), undecidable_source=UndecidableSource.GATE)


def test_gate_exception_is_a_bug_not_an_allow():
    with pytest.raises(GateBugError, match="test_buggy"):
        registry(BuggyGate()).evaluate(FLIGHT_CALL, state())


def test_same_input_same_decision():
    reg = registry(CabinGate(), FixedGate("z", outcome="block"))
    s = state(cabin="basic_economy")
    assert reg.evaluate(FLIGHT_CALL, s) == reg.evaluate(FLIGHT_CALL, s)


def test_registry_fingerprint_changes_with_gate_version_only():
    a = registry(FixedGate("x"), FixedGate("y")).fingerprint()
    b = registry(FixedGate("y"), FixedGate("x")).fingerprint()
    c = registry(FixedGate("x", version=2), FixedGate("y")).fingerprint()
    assert a == b
    assert a != c


# ------------------------------------------------ τ²-bench에 의존하지 않는다


def test_library_does_not_import_tau2():
    src = str(Path(__file__).resolve().parent.parent / "src")
    code = (
        f"import sys; sys.path.insert(0, {src!r});"
        "import tool_call_guard.core, tool_call_guard.feedback, tool_call_guard.log, tool_call_guard.airline.state, tool_call_guard.airline.tool_backed;"
        "print('tau2' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
