"""τ²-bench 연결 테스트 (9번 3단계). 실제 항공 환경과 도구를 쓰고, 모델 API(generate)만 가짜로 바꾼다."""

import pytest
from tau2.data_model.message import AssistantMessage, MultiToolMessage, ToolMessage, UserMessage
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.registry import registry as tau2_registry
from tau2.utils.errors import NonRetryableError

import agents.graph as graph_module
import agents.tau2_agent as agent_module
from agents.graph import WITHHELD_TEXT
from agents.tau2_agent import (
    AGENT_NAME,
    GuardedLangGraphAgent,
    RunSettings,
    configure,
    create_guarded_agent,
    register,
)
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, GateResult, StateFailurePolicy
from tool_call_guard.feedback import BLOCKED_TEXT
from tool_call_guard.log import DecisionLog


class BlockCancelOf:
    """테스트 전용: 지정한 예약의 취소를 막는다."""

    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("policy.md:0",)

    def __init__(self, reservation_id, gate_id="test_block_cancel"):
        self.reservation_id = reservation_id
        self.gate_id = gate_id

    def check(self, call, state):
        res = state.get_reservation(call.arguments["reservation_id"])  # 실제 환경을 읽는다
        if res is not None and res.reservation_id == self.reservation_id:
            return GateResult.block(self.gate_id, self.rule_refs, reason="Test block.", hint="Test hint.")
        return GateResult.allow(self.gate_id, self.rule_refs)


@pytest.fixture
def env():
    return tau2_registry.get_env_constructor("airline")()


@pytest.fixture
def two_reservations(env):
    active = [r.reservation_id for r in env.tools.db.reservations.values() if r.status is None]
    return active[0], active[1]


def make_settings(tmp_path, *gates, condition="E", **kwargs):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    for g in gates:
        reg.register(g)
    return RunSettings(
        run_name="run", condition=condition, registry=reg,
        decision_log_path=tmp_path / "decisions.jsonl", our_commit="abc", **kwargs,
    )


class FakeGenerate:
    """tau2.utils.llm_utils.generate 대신 쓰는 가짜. 받은 인자를 기억하고 정해진 응답을 돌려준다."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def reply(*tool_calls, content=None, cost=0.001):
    return AssistantMessage(
        role="assistant", content=content, tool_calls=list(tool_calls) or None,
        usage={"prompt_tokens": 100, "completion_tokens": 10}, cost=cost, raw_data={"id": "r"},
    )


def cancel(reservation_id, call_id="c1"):
    return Tau2ToolCall(id=call_id, name="cancel_reservation", arguments={"reservation_id": reservation_id})


def make_agent(env, settings, task_id="0"):
    return GuardedLangGraphAgent(env.get_tools(), env.get_policy(), "fake/model", {"temperature": 0}, task_id=task_id, settings=settings)


def user(text="hi"):
    return UserMessage(role="user", content=text)


# ------------------------------------------------ 기본 동작


def test_turn_puts_sim_id_in_raw_data_and_records(env, tmp_path, monkeypatch, two_reservations):
    good, bad = two_reservations
    fake = FakeGenerate(reply(cancel(good)))
    monkeypatch.setattr(agent_module, "generate", fake)
    agent = make_agent(env, make_settings(tmp_path, BlockCancelOf(bad)))
    state = agent.get_init_state()
    out, state = agent.generate_next_message(user(), state)

    assert out.tool_calls[0].arguments == {"reservation_id": good}
    guard = out.raw_data["tool_call_guard"]
    assert guard["sim_id"] == agent.sim_id and guard["run_name"] == "run" and guard["condition"] == "E"
    [rec] = DecisionLog(tmp_path / "decisions.jsonl").read()
    assert rec.sim_id == agent.sim_id and rec.task_id == "0" and rec.turn == 1
    assert state.messages[-1] is out


def test_each_agent_object_gets_its_own_sim_id(env, tmp_path):
    settings = make_settings(tmp_path)
    assert make_agent(env, settings).sim_id != make_agent(env, settings).sim_id


def test_blocked_attempt_stays_in_history_for_next_turn(env, tmp_path, monkeypatch, two_reservations):
    good, bad = two_reservations
    fake = FakeGenerate(reply(cancel(bad)), reply(content="I can't cancel that."), reply(content="Anything else?"))
    monkeypatch.setattr(agent_module, "generate", fake)
    agent = make_agent(env, make_settings(tmp_path, BlockCancelOf(bad)))
    state = agent.get_init_state()
    out, state = agent.generate_next_message(user("cancel"), state)
    assert out.content == "I can't cancel that."
    roles = [m.role for m in state.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]  # 차단된 시도, 차단 문장, 넘긴 응답
    assert state.messages[2].content.startswith(BLOCKED_TEXT)

    agent.generate_next_message(user("ok"), state)
    third_call_messages = fake.calls[2]["messages"]
    assert any(isinstance(m, ToolMessage) and m.content.startswith(BLOCKED_TEXT) for m in third_call_messages)


def test_model_function_only_calls_api_with_tools_and_tool_choice(env, tmp_path, monkeypatch, two_reservations):
    good, bad = two_reservations
    always_bad = [reply(cancel(bad, f"c{i}")) for i in range(2)]
    fake = FakeGenerate(*always_bad, reply(content="Sorry."))
    monkeypatch.setattr(agent_module, "generate", fake)
    agent = make_agent(env, make_settings(tmp_path, BlockCancelOf(bad), max_replans=1))
    agent.set_seed(7)  # τ²-bench가 시행마다 부른다
    out, _ = agent.generate_next_message(user(), agent.get_init_state())
    assert out.content == "Sorry."
    assert [c["tool_choice"] for c in fake.calls] == [None, None, "none"]
    assert all(c["tools"] == agent.tools for c in fake.calls)  # 도구 없는 호출에도 tools는 그대로
    assert all(c["seed"] == 7 and c["temperature"] == 0 for c in fake.calls)
    assert out.raw_data["tool_call_guard"]["replan_limit_hit"] is True


def test_multi_tool_message_input_is_unpacked(env, tmp_path, monkeypatch):
    fake = FakeGenerate(reply(content="done"))
    monkeypatch.setattr(agent_module, "generate", fake)
    agent = make_agent(env, make_settings(tmp_path))
    msgs = MultiToolMessage(
        role="tool",
        tool_messages=[
            ToolMessage(id="a", role="tool", content="x", requestor="assistant"),
            ToolMessage(id="b", role="tool", content="y", requestor="assistant"),
        ],
    )
    _, state = agent.generate_next_message(msgs, agent.get_init_state())
    assert [m.id for m in state.messages[:2]] == ["a", "b"]


# ------------------------------------------------ withheld (사용자 결정 3)


def test_allowed_write_withheld_by_sibling_block(env, tmp_path, monkeypatch, two_reservations):
    good, bad = two_reservations
    both = reply(cancel(good, "w1"), cancel(bad, "w2"))
    fake = FakeGenerate(both, reply(content="Only one at a time."))
    monkeypatch.setattr(agent_module, "generate", fake)
    agent = make_agent(env, make_settings(tmp_path, BlockCancelOf(bad)))
    _, state = agent.generate_next_message(user(), agent.get_init_state())

    recs = {r.call_id: r for r in DecisionLog(tmp_path / "decisions.jsonl").read()}
    assert recs["w1"].would_block is False and recs["w1"].withheld is True and recs["w1"].enforced is False
    assert recs["w2"].enforced is True and recs["w2"].withheld is False
    tool_msgs = [m for m in state.messages if isinstance(m, ToolMessage)]
    assert tool_msgs[0].content == WITHHELD_TEXT


def test_record_mode_never_withholds(env, tmp_path, monkeypatch, two_reservations):
    good, bad = two_reservations
    fake = FakeGenerate(reply(cancel(good, "w1"), cancel(bad, "w2")))
    monkeypatch.setattr(agent_module, "generate", fake)
    agent = make_agent(env, make_settings(tmp_path, BlockCancelOf(bad), condition="A"))
    out, _ = agent.generate_next_message(user(), agent.get_init_state())
    assert len(out.tool_calls) == 2  # 기록 모드는 그대로 넘긴다
    assert all(not r.withheld for r in DecisionLog(tmp_path / "decisions.jsonl").read())


# ------------------------------------------------ 모델 호출 경계 (사용자 결정 2)


def test_api_error_propagates_unchanged_for_tau2_retry(env, tmp_path, monkeypatch):
    class FakeRateLimit(Exception):
        pass

    monkeypatch.setattr(agent_module, "generate", FakeGenerate(FakeRateLimit("429")))
    agent = make_agent(env, make_settings(tmp_path))
    with pytest.raises(FakeRateLimit):
        agent.generate_next_message(user(), agent.get_init_state())


def test_bug_in_message_assembly_is_non_retryable(env, tmp_path, monkeypatch):
    def broken(state):
        raise KeyError("history")

    monkeypatch.setattr(graph_module, "messages_for_model", broken)
    monkeypatch.setattr(agent_module, "generate", FakeGenerate(reply(content="never")))
    agent = make_agent(env, make_settings(tmp_path))
    with pytest.raises(NonRetryableError, match="KeyError"):
        agent.generate_next_message(user(), agent.get_init_state())


def test_bug_in_input_handling_is_non_retryable(env, tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "generate", FakeGenerate(reply(content="never")))
    agent = make_agent(env, make_settings(tmp_path))
    state = agent.get_init_state()
    state.messages = None  # 상태가 깨진 경우 (우리 버그)
    with pytest.raises(NonRetryableError, match="입력 메시지 처리"):
        agent.generate_next_message(user(), state)


def test_model_returning_wrong_type_is_non_retryable(env, tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "generate", FakeGenerate("not a message"))
    agent = make_agent(env, make_settings(tmp_path))
    with pytest.raises(NonRetryableError, match="AssistantMessage"):
        agent.generate_next_message(user(), agent.get_init_state())


# ------------------------------------------------ 설정과 등록


def test_factory_requires_configuration():
    configure(None)
    with pytest.raises(NonRetryableError, match="실행 설정"):
        create_guarded_agent(tools=[], domain_policy="p", llm="x", task=None)


def test_factory_builds_agent_with_task_id(env, tmp_path):
    class Task:
        id = "5"

    configure(make_settings(tmp_path))
    try:
        agent = create_guarded_agent(env.get_tools(), env.get_policy(), llm="x", llm_args={}, task=Task())
    finally:
        configure(None)
    assert agent.run_context.task_id == "5"


def test_register_is_idempotent():
    register()
    register()
    assert tau2_registry.get_agent_factory(AGENT_NAME) is create_guarded_agent


def test_settings_reject_server_policy_and_unimplemented_condition(tmp_path):
    server_reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    with pytest.raises(ValueError, match="RAISE"):
        RunSettings("run", "E", server_reg, tmp_path / "d.jsonl", None)
    with pytest.raises(ValueError, match="구현된 조건"):
        make_settings(tmp_path, condition="F")
