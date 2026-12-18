import pytest

from tests.fakes import FixedGate
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import Decision, GateRegistry, GateResult, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import BLOCKED_TEXT, FeedbackLevel, render_block

CALL = ToolCall("update_reservation_flights", {"reservation_id": "RES001"})


def blocked_decision() -> Decision:
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    reg.register(FixedGate("gate_one", outcome="block"))
    reg.register(FixedGate("gate_two", outcome="block"))
    reg.register(FixedGate("gate_three"))
    return reg.evaluate(CALL, state=None)


def test_condition_c_shows_only_fixed_text():
    text = render_block(blocked_decision(), FeedbackLevel.BLOCK_ONLY)
    assert text == BLOCKED_TEXT
    for leaked in ("gate_one", "gate_two", "reason", "hint"):
        assert leaked not in text


def test_condition_d_adds_every_reason_but_no_hint():
    text = render_block(blocked_decision(), FeedbackLevel.WITH_REASON)
    assert text.splitlines() == [BLOCKED_TEXT, "- Reason: gate_one reason", "- Reason: gate_two reason"]


def test_condition_e_adds_reason_and_hint_per_gate():
    text = render_block(blocked_decision(), FeedbackLevel.WITH_HINT)
    assert text.splitlines() == [
        BLOCKED_TEXT,
        "- Reason: gate_one reason",
        "  How to fix: gate_one hint",
        "- Reason: gate_two reason",
        "  How to fix: gate_two hint",
    ]


def test_same_decision_three_levels_share_prefix():
    decision = blocked_decision()
    c, d, e = (render_block(decision, level) for level in FeedbackLevel)
    assert d.startswith(c) and e.startswith(BLOCKED_TEXT)


def test_no_block_message_for_allowed_decision():
    allowed = Decision(CALL, (GateResult.allow("g", ["policy.md:1"]),), checked=True)
    with pytest.raises(ValueError):
        render_block(allowed, FeedbackLevel.WITH_HINT)
