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
    ToolCall,
)

FLIGHT_CALL = ToolCall("update_reservation_flights", {"reservation_id": "RES001", "cabin": "economy", "flights": []}, "c1")


def registry(*gates):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS)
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


def test_state_unavailable_becomes_undecidable_and_allowed():
    decision = registry(CabinGate()).evaluate(FLIGHT_CALL, state(unavailable=True))
    assert not decision.blocked
    assert decision.results[0].outcome is Outcome.UNDECIDABLE
    assert "state unavailable" in decision.results[0].undecidable_reason


def test_missing_data_returns_undecidable_from_gate():
    decision = registry(CabinGate()).evaluate(
        ToolCall("update_reservation_flights", {"reservation_id": "NOPE"}), state()
    )
    assert decision.undecidable_results and not decision.blocked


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
        "import tool_call_guard.core, tool_call_guard.feedback, tool_call_guard.log, tool_call_guard.airline.state;"
        "print('tau2' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
