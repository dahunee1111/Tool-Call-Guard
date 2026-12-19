"""오류 경로 표 (τ²-bench 연결 코드의 경계에서).

우리 코드의 버그는 모두 NonRetryableError로 나가야 한다. τ²-bench는 그 밖의 예외를 시행째 재시도하고
infrastructure_error로 기록하므로, 버그가 API 장애처럼 보이게 된다 (CLAUDE.md 에이전트 루프 원칙).
모델 장애(모델 호출 함수의 예외)는 원래 예외 그대로 나가야 한다 (τ²-bench가 재시도한다).

이 표는 일반 계층 분리(그래프가 τ²-bench를 import하지 않게 한 변경) 전에 먼저 만들어 통과시키고,
분리 뒤에도 그대로 통과하는지로 오류 경로가 하나도 바뀌지 않았음을 확인한다.

| # | 경우 | 어디서 | 기대 |
| --- | --- | --- | --- |
| 1 | 실행 설정 없음 | 팩토리 | NonRetryableError |
| 2 | 과제 ID 없음 | 에이전트 생성 | NonRetryableError |
| 3 | 기록에 허용되지 않는 메시지 | 초기 상태 | NonRetryableError |
| 4 | 입력 메시지 처리 버그 | 턴 시작 | NonRetryableError |
| 5 | 상태 갱신 버그 | 턴 끝 | NonRetryableError |
| 6 | 측정 실행에 사람 승인 규칙 | 그래프 실행 전 | NonRetryableError |
| 7 | 그래프 단계 한도 초과 | 그래프 | NonRetryableError |
| 8 | 모델 응답 형식 이상 | 그래프 (call_model) | NonRetryableError |
| 9 | 게이트 예외 (GateBugError) | 그래프 (guard) | NonRetryableError |
| 10 | 측정 모드의 상태 읽기 실패 (StateReadFailure) | 그래프 (guard) | NonRetryableError |
| 11 | 모델에 보낼 메시지 조립 버그 | 그래프 (call_model) | NonRetryableError |
| 12 | 판정 기록 쓰기 실패 | 그래프 (guard) | NonRetryableError |
| 13 | 차단 문장 만들기 버그 | 그래프 (guard) | NonRetryableError |
| 14 | 도구 결과 메시지(차단 문장 자리) 만들기 버그 | 그래프 (replan) | NonRetryableError |
| 15 | 도구 호출 떼어 내기 버그 | 그래프 (call_model_no_tools) | NonRetryableError |
| 16 | 최종 메시지에 합계 넣기 버그 | 그래프 (emit) | NonRetryableError |
| 17 | 모델 장애 (첫 호출) | 모델 호출 함수 | 원래 예외 |
| 18 | 모델 장애 (차단 뒤 다시 부른 호출) | 모델 호출 함수 | 원래 예외 |
| 19 | 모델 호출 함수가 NonRetryableError를 냄 | 모델 호출 함수 | 원래 예외 (NonRetryableError) |
"""

import functools

import pytest
from tau2.data_model.message import AssistantMessage, SystemMessage, UserMessage
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.registry import registry as tau2_registry
from tau2.utils.errors import NonRetryableError

import agents.graph as graph_module
import agents.tau2_agent as agent_module
from tests.fakes import BuggyGate, CabinGate, FakeAirlineState
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, GateResult, StateFailurePolicy
from tool_call_guard.log import DecisionLog

# 14번(도구 결과 메시지 만들기)을 고장 낼 곳: 도구 결과 메시지를 만드는 τ²-bench 자료형을 가져온 모듈
TOOL_MESSAGE_MODULE = "agents.tau2_messages"


class BlockAll:
    gate_id = "test_block_all"
    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("policy.md:0",)

    def check(self, call, state):
        return GateResult.block(self.gate_id, self.rule_refs, reason="Blocked.", hint="Hint.")


class BrokenCopy(AssistantMessage):
    """model_copy에서 예외를 내는 응답 (도구 호출 떼어 내기와 최종 메시지 조립을 고장 낸다)."""

    def model_copy(self, *args, **kwargs):
        raise RuntimeError("broken model_copy")


class FakeGenerate:
    def __init__(self, *replies):
        self.replies = list(replies)

    def __call__(self, **kwargs):
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def reply(*calls, content=None, cls=AssistantMessage):
    return cls(role="assistant", content=content, tool_calls=list(calls) or None,
               usage={"prompt_tokens": 1, "completion_tokens": 1}, cost=0.0, raw_data={})


def cancel(cid="c1"):
    return Tau2ToolCall(id=cid, name="cancel_reservation", arguments={"reservation_id": "4WQ150"})


def flights(cid="f1"):
    return Tau2ToolCall(id=cid, name="update_reservation_flights", arguments={"reservation_id": "4WQ150"})


@pytest.fixture
def env():
    return tau2_registry.get_env_constructor("airline")()


def make_agent(env, tmp_path, *gates, condition="E", max_replans=3, task_id="0"):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    for g in gates:
        reg.register(g)
    settings = agent_module.RunSettings(run_name="run", condition=condition, registry=reg,
                                        decision_log_path=tmp_path / "d.jsonl", our_commit="abc", max_replans=max_replans)
    return agent_module.GuardedLangGraphAgent(env.get_tools(), env.get_policy(), "fake/model", {}, task_id=task_id, settings=settings)


def turn(agent, *replies, monkeypatch, state=None):
    monkeypatch.setattr(agent_module, "generate", FakeGenerate(*replies))
    return agent.generate_next_message(UserMessage(role="user", content="hi"), state or agent.get_init_state())


def expect_non_retryable(match, fn):
    with pytest.raises(NonRetryableError, match=match) as e:
        fn()
    assert type(e.value) is NonRetryableError  # 다른 예외가 새어 나가지 않는다


# ------------------------------------------------ 1-5: 연결 코드 자체


def test_01_missing_settings():
    agent_module.configure(None)
    expect_non_retryable("실행 설정", lambda: agent_module.create_guarded_agent(tools=[], domain_policy="p", llm="x", task=None))


def test_02_missing_task_id(env, tmp_path):
    expect_non_retryable("과제 ID", lambda: make_agent(env, tmp_path, task_id=""))


def test_03_invalid_history_message(env, tmp_path):
    agent = make_agent(env, tmp_path)
    expect_non_retryable("에이전트 기록", lambda: agent.get_init_state([SystemMessage(role="system", content="x")]))


def test_04_input_handling_bug(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path)
    state = agent.get_init_state()
    state.messages = None
    expect_non_retryable("입력 메시지 처리", lambda: turn(agent, reply(content="x"), monkeypatch=monkeypatch, state=state))


def test_05_state_update_bug(env, tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "run_turn", lambda g, h, c: graph_module.TurnResult(final=reply(content="x"), turn_messages=None))
    agent = make_agent(env, tmp_path)
    expect_non_retryable("상태 갱신", lambda: turn(agent, monkeypatch=monkeypatch))


# ------------------------------------------------ 6-16: 그래프 안의 버그


def test_06_approval_rule_in_measurement(env, tmp_path, monkeypatch):
    monkeypatch.setattr(agent_module, "LoopContext", functools.partial(graph_module.LoopContext, approval_rule=lambda r: True))
    agent = make_agent(env, tmp_path)
    expect_non_retryable("승인", lambda: turn(agent, reply(content="x"), monkeypatch=monkeypatch))


def test_07_graph_step_limit(env, tmp_path, monkeypatch):
    monkeypatch.setattr(graph_module, "recursion_limit", lambda r: 1)
    agent = make_agent(env, tmp_path)
    expect_non_retryable("그래프 단계 한도", lambda: turn(agent, reply(content="x"), monkeypatch=monkeypatch))


def test_08_wrong_reply_type(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path)
    expect_non_retryable("AssistantMessage", lambda: turn(agent, "not a message", monkeypatch=monkeypatch))


def test_09_gate_bug(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path, BuggyGate())
    expect_non_retryable("test_buggy", lambda: turn(agent, reply(flights()), monkeypatch=monkeypatch))


def test_10_state_read_failure_in_measurement(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path, CabinGate())
    agent.state_reader = FakeAirlineState(unavailable=True)
    expect_non_retryable("상태 읽기", lambda: turn(agent, reply(flights()), monkeypatch=monkeypatch))


def test_11_message_assembly_bug(env, tmp_path, monkeypatch):
    def broken(state):
        raise KeyError("history")

    monkeypatch.setattr(graph_module, "messages_for_model", broken)
    agent = make_agent(env, tmp_path)
    expect_non_retryable("KeyError: .history.", lambda: turn(agent, reply(content="x"), monkeypatch=monkeypatch))


def test_12_decision_log_write_failure(env, tmp_path, monkeypatch):
    def broken(self, record):
        raise OSError("disk full")

    monkeypatch.setattr(DecisionLog, "append", broken)
    agent = make_agent(env, tmp_path, BlockAll())
    expect_non_retryable("OSError: disk full", lambda: turn(agent, reply(cancel()), monkeypatch=monkeypatch))


def test_13_block_message_bug(env, tmp_path, monkeypatch):
    def broken(decision, level):
        raise ValueError("render")

    monkeypatch.setattr(graph_module, "render_block", broken)
    agent = make_agent(env, tmp_path, BlockAll())
    expect_non_retryable("ValueError: render", lambda: turn(agent, reply(cancel()), monkeypatch=monkeypatch))


def test_14_tool_result_message_bug(env, tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise TypeError("tool message")

    monkeypatch.setattr(f"{TOOL_MESSAGE_MODULE}.ToolMessage", broken)
    agent = make_agent(env, tmp_path, BlockAll())
    expect_non_retryable("TypeError: tool message", lambda: turn(agent, reply(cancel()), monkeypatch=monkeypatch))


def test_15_strip_tool_calls_bug(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path, BlockAll(), max_replans=0)
    expect_non_retryable("broken model_copy",
                         lambda: turn(agent, reply(cancel()), reply(cancel("c2"), cls=BrokenCopy), monkeypatch=monkeypatch))


def test_16_finalize_bug(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path)
    expect_non_retryable("broken model_copy", lambda: turn(agent, reply(content="x", cls=BrokenCopy), monkeypatch=monkeypatch))


# ------------------------------------------------ 17-19: 모델 장애는 원래 예외 그대로


class FakeRateLimit(Exception):
    pass


def test_17_model_failure_on_first_call(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path)
    with pytest.raises(FakeRateLimit) as e:
        turn(agent, FakeRateLimit("429"), monkeypatch=monkeypatch)
    assert type(e.value) is FakeRateLimit


def test_18_model_failure_after_block(env, tmp_path, monkeypatch):
    agent = make_agent(env, tmp_path, BlockAll())
    with pytest.raises(TimeoutError) as e:
        turn(agent, reply(cancel()), TimeoutError("slow"), monkeypatch=monkeypatch)
    assert type(e.value) is TimeoutError


def test_19_model_raising_non_retryable_passes_through_as_is(env, tmp_path, monkeypatch):
    original = NonRetryableError("from model")
    agent = make_agent(env, tmp_path)
    with pytest.raises(NonRetryableError) as e:
        turn(agent, original, monkeypatch=monkeypatch)
    assert e.value is original
