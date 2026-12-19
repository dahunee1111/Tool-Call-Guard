"""LangGraph 한 턴 그래프 테스트 (9번 2단계). 모델은 정해진 응답을 돌려주는 가짜다 (API 호출 없음)."""

import pytest
from langgraph.types import Command
from tau2.data_model.message import AssistantMessage, SystemMessage, ToolMessage, UserMessage
from tau2.data_model.message import ToolCall as Tau2ToolCall
from agents.graph import (
    CONDITIONS,
    DEFAULT_MAX_REPLANS,
    NO_TOOLS_FALLBACK_TEXT,
    REJECTED_TEXT,
    WITHHELD_TEXT,
    LoopBugError,
    LoopContext,
    build_turn_graph,
    longest_path_steps,
    recursion_limit,
    run_turn,
)
from agents.tau2_messages import TAU2_MESSAGES
from tests.fakes import BuggyGate, CabinGate, FakeAirlineState, reservation
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, record_airline_reads
from tool_call_guard.core import GateRegistry, GateResult, StateFailurePolicy
from tool_call_guard.feedback import BLOCKED_TEXT
from tool_call_guard.log import DecisionLog, RunContext

HISTORY = [
    SystemMessage(role="system", content="policy"),
    UserMessage(role="user", content="please cancel my reservation"),
]


def tc(name, call_id="t1", **arguments):
    return Tau2ToolCall(id=call_id, name=name, arguments=arguments)


def reply(*tool_calls, content=None, prompt=100, completion=10, cost=0.001, raw=None):
    return AssistantMessage(
        role="assistant",
        content=content,
        tool_calls=list(tool_calls) or None,
        usage={"prompt_tokens": prompt, "completion_tokens": completion},
        cost=cost,
        raw_data=raw or {"id": "resp"},
    )


class ScriptedModel:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []  # (메시지 목록, 도구 사용 여부)

    def __call__(self, messages, use_tools):
        self.calls.append((list(messages), use_tools))
        if not self.replies:
            raise AssertionError("모델이 예상보다 많이 불렸다")
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class BadIdGate:
    """테스트 전용: 예약 번호가 BAD면 취소를 막는다. 상태를 읽지 않는다."""

    gate_id = "test_bad_id"
    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("policy.md:0",)

    def check(self, call, state):
        if call.arguments.get("reservation_id") == "BAD":
            return GateResult.block(self.gate_id, self.rule_refs, reason="Reservation BAD is bad.", hint="Use GOOD.")
        return GateResult.allow(self.gate_id, self.rule_refs)


def registry(*gates, policy=StateFailurePolicy.RAISE):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=policy)
    for g in gates or (BadIdGate(),):
        reg.register(g)
    return reg


def context(model, condition="E", reg=None, state=None, log=None, **kwargs):
    return LoopContext(
        condition=CONDITIONS[condition],
        registry=reg or registry(),
        state_reader=state or FakeAirlineState(reservations={"RES001": reservation(cabin="basic_economy")}),
        model=model,
        run_context=RunContext("run", condition, "0", "sim-test"),
        record_reads=record_airline_reads,
        messages=TAU2_MESSAGES,
        decision_log=log,
        turn=1,
        **kwargs,
    )


def run(model, condition="E", **kwargs):
    log = kwargs.pop("log", None)
    return run_turn(build_turn_graph(), HISTORY, context(model, condition, log=log, **kwargs))


# ------------------------------------------------ 막지 않는 경우


def test_text_reply_passes_through():
    model = ScriptedModel(reply(content="Hello"))
    result = run(model)
    assert result.final.content == "Hello"
    assert result.turn_messages == []
    assert model.calls[0] == (HISTORY, True)
    guard = result.final.raw_data["tool_call_guard"]
    assert guard["replans"] == 0 and guard["replan_limit_hit"] is False
    assert result.final.raw_data["id"] == "resp"  # 원래 raw_data는 그대로 둔다


def test_read_call_is_not_checked_or_recorded(tmp_path):
    log = DecisionLog(tmp_path / "d.jsonl")
    result = run(ScriptedModel(reply(tc("get_reservation_details", reservation_id="BAD"))), log=log)
    assert result.final.tool_calls[0].name == "get_reservation_details"
    assert log.read() == []


def test_allowed_write_passes_and_is_recorded(tmp_path):
    log = DecisionLog(tmp_path / "d.jsonl")
    result = run(ScriptedModel(reply(tc("cancel_reservation", reservation_id="GOOD"))), log=log)
    assert result.final.tool_calls[0].arguments == {"reservation_id": "GOOD"}
    [rec] = log.read()
    assert rec.would_block is False and rec.enforced is False
    assert rec.turn == 1 and rec.attempt == 0


@pytest.mark.parametrize("condition", ["A", "B"])
def test_record_mode_does_not_block(tmp_path, condition):
    log = DecisionLog(tmp_path / "d.jsonl")
    model = ScriptedModel(reply(tc("cancel_reservation", reservation_id="BAD")))
    result = run(model, condition, log=log)
    assert result.final.tool_calls[0].arguments == {"reservation_id": "BAD"}  # 그대로 넘긴다
    assert len(model.calls) == 1
    [rec] = log.read()
    assert rec.would_block is True and rec.enforced is False and rec.message_sent is None


# ------------------------------------------------ 막는 경우


def test_block_then_replan_condition_e(tmp_path):
    log = DecisionLog(tmp_path / "d.jsonl")
    blocked = reply(tc("cancel_reservation", reservation_id="BAD"), prompt=100, completion=10, cost=0.001)
    fixed = reply(tc("cancel_reservation", "t2", reservation_id="GOOD"), prompt=150, completion=12, cost=0.002)
    model = ScriptedModel(blocked, fixed)
    result = run(model, "E", log=log)

    # 넘기는 메시지는 고친 응답이다
    assert result.final.tool_calls[0].arguments == {"reservation_id": "GOOD"}
    # 내부 기록: 차단된 응답과 도구 결과 자리의 차단 문장
    assert [type(m) for m in result.turn_messages] == [AssistantMessage, ToolMessage]
    assert result.turn_messages[0].tool_calls[0].arguments == {"reservation_id": "BAD"}
    block_msg = result.turn_messages[1]
    assert block_msg.id == "t1" and block_msg.error is True
    assert block_msg.content.splitlines() == [
        BLOCKED_TEXT,
        "- Reason: Reservation BAD is bad.",
        "  How to fix: Use GOOD.",
    ]
    # 두 번째 호출은 차단 문장을 본다
    assert model.calls[1][0] == HISTORY + result.turn_messages
    # 비용과 토큰은 두 호출의 합
    assert result.final.usage == {"prompt_tokens": 250, "completion_tokens": 22}
    assert result.final.cost == pytest.approx(0.003)
    guard = result.final.raw_data["tool_call_guard"]
    assert guard["replans"] == 1 and len(guard["model_calls"]) == 2
    assert guard["blocked_attempts"][0]["tool_results"][0]["content"] == block_msg.content
    # 판정 기록: 막은 것 하나, 허용한 것 하나
    first, second = log.read()
    assert first.enforced and first.message_sent == block_msg.content and first.attempt == 0
    assert not second.would_block and second.attempt == 1


def test_condition_c_and_d_messages():
    for condition, expected in (
        ("C", [BLOCKED_TEXT]),
        ("D", [BLOCKED_TEXT, "- Reason: Reservation BAD is bad."]),
    ):
        model = ScriptedModel(reply(tc("cancel_reservation", reservation_id="BAD")), reply(content="Sorry."))
        result = run(model, condition)
        assert result.turn_messages[1].content.splitlines() == expected


def test_co_blocked_calls_are_all_withheld():
    both = reply(
        tc("get_reservation_details", "r1", reservation_id="BAD"),
        tc("cancel_reservation", "w1", reservation_id="BAD"),
    )
    model = ScriptedModel(both, reply(content="I cannot do that."))
    result = run(model, "E")
    tool_msgs = result.turn_messages[1:]
    assert [m.id for m in tool_msgs] == ["r1", "w1"]
    assert tool_msgs[0].content == WITHHELD_TEXT
    assert tool_msgs[1].content.startswith(BLOCKED_TEXT)
    assert result.final.raw_data["tool_call_guard"]["co_blocked_replies"] == 1


def test_single_blocked_call_is_not_co_blocked():
    model = ScriptedModel(reply(tc("cancel_reservation", reservation_id="BAD")), reply(content="ok"))
    assert run(model, "E").final.raw_data["tool_call_guard"]["co_blocked_replies"] == 0


def test_replan_limit_then_one_call_without_tools():
    always_bad = [reply(tc("cancel_reservation", f"t{i}", reservation_id="BAD")) for i in range(DEFAULT_MAX_REPLANS + 1)]
    model = ScriptedModel(*always_bad, reply(content="I am unable to cancel this reservation."))
    result = run(model, "E")
    # 첫 호출 1 + 재계획 R + 도구 없는 호출 1
    assert len(model.calls) == DEFAULT_MAX_REPLANS + 2
    assert [use_tools for _, use_tools in model.calls] == [True] * (DEFAULT_MAX_REPLANS + 1) + [False]
    assert result.final.tool_calls is None
    guard = result.final.raw_data["tool_call_guard"]
    assert guard["replan_limit_hit"] is True
    assert guard["replans"] == DEFAULT_MAX_REPLANS + 1
    assert len(result.turn_messages) == 2 * (DEFAULT_MAX_REPLANS + 1)
    assert result.final.cost == pytest.approx(0.001 * (DEFAULT_MAX_REPLANS + 2))


def test_custom_replan_limit():
    model = ScriptedModel(reply(tc("cancel_reservation", reservation_id="BAD")), reply(content="no"))
    result = run(model, "E", max_replans=0)
    assert [u for _, u in model.calls] == [True, False]
    assert result.final.raw_data["tool_call_guard"]["replan_limit_hit"] is True


def test_state_reads_go_through_reader_and_are_recorded(tmp_path):
    log = DecisionLog(tmp_path / "d.jsonl")
    reg = registry(CabinGate())
    model = ScriptedModel(reply(tc("update_reservation_flights", reservation_id="RES001")), reply(content="ok"))
    run(model, "E", reg=reg, log=log)
    [rec] = log.read()
    assert rec.blocking_gates == ["test_cabin"]
    assert rec.state_reads == [{"method": "get_reservation", "key": ["RES001"], "found": True}]


# ------------------------------------------------ 예외


def test_model_error_is_raised_as_is_for_tau2_retry():
    class FakeApiError(Exception):
        pass

    with pytest.raises(FakeApiError):
        run(ScriptedModel(FakeApiError("rate limited")))


def test_model_error_after_block_is_raised_as_is():
    with pytest.raises(TimeoutError):
        run(ScriptedModel(reply(tc("cancel_reservation", reservation_id="BAD")), TimeoutError("slow")))


def test_gate_bug_becomes_non_retryable():
    reg = registry(BuggyGate())
    with pytest.raises(LoopBugError, match="test_buggy"):
        run(ScriptedModel(reply(tc("update_reservation_flights", reservation_id="RES001"))), reg=reg)


def test_measurement_state_failure_becomes_non_retryable():
    reg = registry(CabinGate(), policy=StateFailurePolicy.RAISE)
    with pytest.raises(LoopBugError, match="상태 읽기"):
        run(
            ScriptedModel(reply(tc("update_reservation_flights", reservation_id="RES001"))),
            reg=reg,
            state=FakeAirlineState(unavailable=True),
        )


def test_tool_call_from_no_tools_call_is_stripped_with_fallback_text(tmp_path):
    """tool_choice="none"이 무시돼 도구 호출이 오면 실행을 멈추지 않고 떼어 낸다. 글이 없으면 고정 문장."""
    log = DecisionLog(tmp_path / "d.jsonl")
    model = ScriptedModel(
        reply(tc("cancel_reservation", reservation_id="BAD")),
        reply(tc("cancel_reservation", "t9", reservation_id="BAD")),
    )
    result = run(model, "E", max_replans=0, log=log)
    assert result.final.tool_calls is None
    assert result.final.content == NO_TOOLS_FALLBACK_TEXT
    guard = result.final.raw_data["tool_call_guard"]
    assert guard["no_tools_violation"] is True and guard["used_fallback_text"] is True
    assert guard["dropped_tool_calls"] == [{"id": "t9", "name": "cancel_reservation", "arguments": {"reservation_id": "BAD"}}]
    # 떼어 낸 호출은 판정 기록에 남기지 않는다 (게이트에 내지 않았다). 첫 차단 1건만 있다.
    assert [r.call_id for r in log.read()] == ["t1"]
    assert result.final.cost == pytest.approx(0.002)  # 두 호출 모두 합산


def test_no_tools_violation_keeps_model_text():
    model = ScriptedModel(
        reply(tc("cancel_reservation", reservation_id="BAD")),
        reply(tc("cancel_reservation", "t9", reservation_id="BAD"), content="I cannot cancel it."),
    )
    result = run(model, "E", max_replans=0)
    assert result.final.content == "I cannot cancel it." and result.final.tool_calls is None
    guard = result.final.raw_data["tool_call_guard"]
    assert guard["no_tools_violation"] is True and guard["used_fallback_text"] is False


def test_normal_turn_has_no_violation_fields_set():
    guard = run(ScriptedModel(reply(content="hi"))).final.raw_data["tool_call_guard"]
    assert guard["no_tools_violation"] is False and guard["dropped_tool_calls"] == [] and guard["used_fallback_text"] is False


def test_recursion_limit_is_just_above_longest_path():
    # 가장 긴 정상 경로(test_replan_limit_then_one_call_without_tools)가 통과하는 가장 작은 한도
    assert recursion_limit(DEFAULT_MAX_REPLANS) == longest_path_steps(DEFAULT_MAX_REPLANS) + 1
    assert longest_path_steps(0) == 5  # call_model, guard, replan, call_model_no_tools, emit


# ------------------------------------------------ 사람 승인 (시연용만)


def test_measurement_graph_has_no_approval_path():
    nodes = set(build_turn_graph().get_graph().nodes)
    assert "approval" not in nodes
    assert {"call_model", "guard", "replan", "call_model_no_tools", "emit"} <= nodes
    assert build_turn_graph().checkpointer is None


def test_measurement_run_rejects_approval_rule():
    with pytest.raises(LoopBugError, match="승인"):
        run(ScriptedModel(reply(content="hi")), approval_rule=lambda r: True)


def _approval_run(answer):
    graph = build_turn_graph(with_approval=True)
    assert "approval" in set(graph.get_graph().nodes)
    model = ScriptedModel(reply(tc("cancel_reservation", reservation_id="GOOD")), reply(content="Okay, I will not."))
    ctx = context(model, "E", approval_rule=lambda r: any(t.name == "cancel_reservation" for t in r.tool_calls or []))
    config = {"configurable": {"thread_id": "demo-1"}}
    paused = graph.invoke({"history": HISTORY, "replans": 0}, config, context=ctx, version="v2")
    assert paused.interrupts[0].value["tool_calls"][0]["name"] == "cancel_reservation"
    return graph.invoke(Command(resume=answer), config, context=ctx, version="v2").value, model


def test_demo_graph_approval_approve():
    out, model = _approval_run("approve")
    assert out["final"].tool_calls[0].name == "cancel_reservation"
    assert len(model.calls) == 1


def test_demo_graph_approval_reject_replans():
    out, model = _approval_run("reject")
    assert out["final"].content == "Okay, I will not."
    assert out["turn_messages"][1].content == REJECTED_TEXT
    assert len(model.calls) == 2
