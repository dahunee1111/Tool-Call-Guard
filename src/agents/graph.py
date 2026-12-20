"""LangGraph 에이전트 루프의 한 턴 (9번 2단계). 설계: docs/design.md 4절 "LangGraph 에이전트 루프".

τ²-bench가 에이전트에게 메시지를 하나 줄 때마다 그래프를 한 번 실행한다.

    START → call_model → guard ─┬─ 도구 호출 없음 / 차단 없음 / 기록 모드 ──→ emit → END
                  ▲             ├─ 승인 필요 (시연용 그래프만) ──→ approval ─┬→ emit
                  │             │                                          └→ replan
                  │             └─ 차단 (차단 모드) ──→ replan ─┬─ 재계획 R회 이하 ─┘(call_model로)
                  └─────────────────────────────────────────────┘
                                                                └─ R회 초과 → call_model_no_tools → emit

- 도구는 이 그래프가 실행하지 않는다. emit이 돌려준 메시지를 τ²-bench 실행기가 실행한다.
- 차단되면 그 응답은 넘기지 않는다. 내부 기록에 [차단된 응답, 도구 결과 자리의 차단 문장]을 넣고
  모델을 다시 부른다. 내부 기록은 다음 턴에도 남는다 (`TurnResult.turn_messages`).
- 한 턴의 모든 모델 호출의 usage와 cost를 합산해 넘기는 메시지에 넣는다.
- 측정용 그래프(`with_approval=False`)에는 approval 노드와 체크포인터가 없다.

이 모듈은 어떤 도메인에도 붙는 일반 계층이다. tool_call_guard.airline과 τ²-bench를 import하지 않는다
(tests/test_layering.py가 고정한다). 도메인과 벤치마크에 묶인 것은 LoopContext로 주입받는다.
- 상태 읽기와 조회 기록: state_reader, record_reads (판정 서비스의 record_reads와 같은 모양)
- 메시지 자료형에 묶인 일 네 가지: messages (MessageAdapter). τ²-bench용은 agents/tau2_messages.py
- 우리 버그는 LoopBugError로 내보낸다. τ²-bench 연결 코드(agents/tau2_agent.py)가 NonRetryableError로 감싼다.
"""

import operator
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from tool_call_guard.core import GateRegistry, Mode, StateRead, ToolCall, thaw
from tool_call_guard.feedback import FeedbackLevel, render_block
from tool_call_guard.log import DecisionLog, RunContext, make_record

WITHHELD_TEXT = "Not executed because another call in the same message was blocked."
REJECTED_TEXT = "This tool call was rejected by a human reviewer and was not executed."
# 도구 없는 호출이 글 없이 도구 호출만 돌려줬을 때 대신 넘기는 문장. 우리가 쓴 말이다 (docs/limitations.md 5절).
NO_TOOLS_FALLBACK_TEXT = "I'm sorry, but I can't complete that action."
DEFAULT_MAX_REPLANS = 3  # 사용자 결정 (2026-12-18). pre-test-freeze 때 고정한다.

# 모델 호출: (메시지 목록, 도구 사용 여부) → 모델 응답. τ²-bench 연결(3단계)에서 generate로 만든다.
# 그래프는 응답의 tool_calls(각각 id, name, arguments), content, usage, cost 속성만 읽는다.
ModelFn = Callable[[list, bool], Any]
# 상태 읽기 구현체를 감싸 조회를 기록한다: 상태 → (감싼 상태, 기록을 돌려주는 함수). 판정 서비스와 같은 모양.
RecordReads = Callable[[Any], tuple[Any, Callable[[], list[StateRead]]]]


class LoopBugError(Exception):
    """에이전트 루프의 버그 (모델 장애가 아닌 모든 예외). 연결 코드가 벤치마크의 재시도하지 않는 예외로 감싼다."""


@dataclass(frozen=True)
class MessageAdapter:
    """메시지 자료형에 묶인 일 네 가지. 이 네 함수 말고는 늘리지 않는다.

    - check_reply(reply) -> None: 모델 호출 함수가 돌려준 값이 모델 응답 자료형인지 확인한다. 아니면 예외를 낸다.
    - tool_result(call_id, content) -> 메시지: 도구 결과 자리에 넣을 메시지를 만든다 (차단 문장, 보류 문장, 거절 문장).
    - without_tool_calls(reply, content) -> 응답: 도구 호출을 떼어 내고 글을 content로 바꾼 응답의 사본을 만든다.
    - finalize(reply, usage, cost, guard_data) -> 응답: 한 턴 합계 usage, cost를 넣고, 원래 raw_data에
      "tool_call_guard": guard_data를 더한 응답의 사본을 만든다. 실행기에 넘길 최종 메시지다.
    """

    check_reply: Callable[[Any], None]
    tool_result: Callable[[str, str], Any]
    without_tool_calls: Callable[[Any, str], Any]
    finalize: Callable[[Any, Optional[dict], Optional[float], dict], Any]


@dataclass(frozen=True)
class ConditionSpec:
    name: str
    mode: Mode
    feedback_level: Optional[FeedbackLevel]
    # 시스템 프롬프트 끝에 정책 인용을 붙이는가 (조건 B). 그래프는 이 값을 쓰지 않는다. 연결 코드가 프롬프트를 만든다.
    prompt_addendum: bool = False


CONDITIONS = {
    "A": ConditionSpec("A", Mode.RECORD, None),
    "B": ConditionSpec("B", Mode.RECORD, None, prompt_addendum=True),  # A + 시스템 프롬프트 끝의 정책 인용
    "C": ConditionSpec("C", Mode.ENFORCE, FeedbackLevel.BLOCK_ONLY),
    "D": ConditionSpec("D", Mode.ENFORCE, FeedbackLevel.WITH_REASON),
    "E": ConditionSpec("E", Mode.ENFORCE, FeedbackLevel.WITH_HINT),
}


@dataclass
class LoopContext:
    """한 턴 실행에 필요한 고정 값 (LangGraph runtime context)."""

    condition: ConditionSpec
    registry: GateRegistry
    state_reader: Any  # 도메인의 상태 읽기 구현체 (게이트가 받는 것)
    model: ModelFn
    run_context: RunContext
    record_reads: RecordReads
    messages: MessageAdapter
    decision_log: Optional[DecisionLog] = None
    our_commit: Optional[str] = None
    turn: Optional[int] = None
    max_replans: int = DEFAULT_MAX_REPLANS
    # 시연용만: 차단되지 않은 응답 중 사람 승인을 받을 것을 고른다. 측정용 그래프에서는 None이어야 한다.
    approval_rule: Optional[Callable[[Any], bool]] = None


class TurnState(TypedDict, total=False):
    history: list  # 이번 턴 전까지의 메시지 (시스템 메시지 포함). 노드는 바꾸지 않는다.
    turn_messages: Annotated[list, operator.add]  # 이번 턴에 내부 기록에 더한 메시지 (차단된 응답, 차단 문장)
    reply: Any  # 가장 최근 모델 응답
    model_calls: Annotated[list, operator.add]  # 모델 호출마다 {"use_tools", "usage", "cost"}
    blocked_results: list  # 마지막 guard에서 막힌 응답의 [tool_call_id, 차단 문장 또는 None] 목록
    replans: int  # 이번 턴에 차단 뒤 다시 부른 횟수
    replan_limit_hit: bool
    no_tools_violation: bool  # 도구 없는 호출이 도구 호출을 돌려줬다 (떼어 내고 실행하지 않았다)
    dropped_tool_calls: list  # 떼어 낸 도구 호출
    used_fallback_text: bool  # 모델이 쓴 글이 없어 고정 문장을 넘겼다
    co_blocked_replies: Annotated[int, operator.add]  # 여러 호출이 함께 막힌 응답 수
    blocked_attempts: Annotated[list, operator.add]  # raw_data에 남길 차단된 시도 요약
    final: Any


class _ModelCallFailed(Exception):
    """모델 호출의 예외를 표시해 두었다가 원래 예외로 다시 던진다 (τ²-bench 재시도에 맡기기 위해)."""

    def __init__(self, original: BaseException):
        super().__init__(repr(original))
        self.original = original


def messages_for_model(state: TurnState) -> list:
    """모델에 보낼 메시지 목록을 만든다. 모델 호출 함수 밖에 둔다.

    모델 호출 함수(LoopContext.model)에서 난 예외는 모두 모델 장애로 보고 τ²-bench 재시도에 맡긴다.
    그래서 메시지를 만드는 일 같은 우리 로직은 이 함수처럼 모델 호출 밖에 두어, 여기서 난 버그가
    LoopBugError로 드러나게 한다.
    """
    return list(state["history"]) + list(state.get("turn_messages", []))


def _call(runtime: Runtime[LoopContext], messages: list, use_tools: bool) -> tuple[Any, dict]:
    try:
        reply = runtime.context.model(messages, use_tools)
    except Exception as e:  # 모델 장애로 본다 (τ²-bench가 재시도)
        raise _ModelCallFailed(e) from e
    # 여기부터는 우리 로직이다. 예외는 LoopBugError가 된다.
    runtime.context.messages.check_reply(reply)
    return reply, {"use_tools": use_tools, "usage": reply.usage, "cost": reply.cost}


def call_model(state: TurnState, runtime: Runtime[LoopContext]) -> dict:
    reply, record = _call(runtime, messages_for_model(state), True)
    return {"reply": reply, "model_calls": [record]}


def call_model_no_tools(state: TurnState, runtime: Runtime[LoopContext]) -> dict:
    """재계획 한도를 넘은 뒤 도구 없이 부른다.

    모델이 그래도 도구 호출을 돌려주면(tool_choice="none"이 전달되지 않거나 무시된 경우) 우리 버그가
    아니라 모델 동작이므로 실행을 멈추지 않는다. 도구 호출은 떼어 내고 실행하지 않는다. 모델이 쓴 글이
    있으면 그 글을, 없으면 고정 문장을 넘긴다. raw_data에 no_tools_violation과 떼어 낸 호출을 남긴다.
    (LiteLLM 1.81.11은 Ollama 요청에서 tool_choice를 뺀다: llms/ollama/chat/transformation.py)
    """
    reply, record = _call(runtime, messages_for_model(state), False)
    if not reply.tool_calls:
        return {"reply": reply, "model_calls": [record]}
    dropped = [{"id": tc.id, "name": tc.name, "arguments": thaw(tc.arguments)} for tc in reply.tool_calls]
    has_text = bool(reply.content and reply.content.strip())
    stripped = runtime.context.messages.without_tool_calls(reply, reply.content if has_text else NO_TOOLS_FALLBACK_TEXT)
    return {
        "reply": stripped,
        "model_calls": [record],
        "no_tools_violation": True,
        "dropped_tool_calls": dropped,
        "used_fallback_text": not has_text,
    }


def guard(state: TurnState, runtime: Runtime[LoopContext]) -> Command:
    ctx = runtime.context
    reply = state["reply"]
    tool_calls = reply.tool_calls or []
    if not tool_calls:
        return Command(goto="emit")

    enforce = ctx.condition.mode is Mode.ENFORCE
    # 1) 모든 호출을 먼저 판정한다. 아직 아무것도 실행되지 않았으므로, 한 응답의 쓰기 호출들은
    #    각각 "아무것도 실행되기 전의 상태"로 판정된다 (docs/limitations.md).
    evaluated = []  # (모델 응답의 도구 호출, decision, 상태 조회 기록, 차단 문장 또는 None)
    for tc in tool_calls:
        reader, reads = ctx.record_reads(ctx.state_reader)
        decision = ctx.registry.evaluate(ToolCall(tc.name, tc.arguments, tc.id), reader)
        message = render_block(decision, ctx.condition.feedback_level) if enforce and decision.blocked else None
        evaluated.append((tc, decision, reads(), message))
    any_blocked = any(message for *_, message in evaluated)

    # 2) 쓰기 호출마다 판정 기록을 남긴다. 다른 호출이 막혀 함께 보류된 호출은 withheld=True.
    for tc, decision, reads, message in evaluated:
        if not decision.checked:
            continue
        record = make_record(
            decision,
            ctx.run_context,
            mode=ctx.condition.mode,
            gate_set_fingerprint=ctx.registry.fingerprint(),
            state_reads=reads,
            feedback_level=ctx.condition.feedback_level if message else None,
            message_sent=message,
            turn=ctx.turn,
            attempt=state.get("replans", 0),
            withheld=any_blocked and message is None,
            our_commit=ctx.our_commit,
        )
        if ctx.decision_log is not None:
            ctx.decision_log.append(record)
    results = [[tc.id, message] for tc, _, _, message in evaluated]  # [tool_call_id, 차단 문장 또는 None]

    if not any(message for _, message in results):
        if ctx.approval_rule is not None and ctx.approval_rule(reply):
            return Command(goto="approval")
        return Command(goto="emit")

    return Command(
        goto="replan",
        update={
            "blocked_results": results,
            "co_blocked_replies": 1 if len(tool_calls) > 1 else 0,
            "blocked_attempts": [
                {
                    "attempt": state.get("replans", 0),
                    "tool_calls": [{"id": tc.id, "name": tc.name, "arguments": thaw(tc.arguments)} for tc in tool_calls],
                    "tool_results": [{"id": tid, "content": message or WITHHELD_TEXT} for tid, message in results],
                }
            ],
        },
    )


def replan(state: TurnState, runtime: Runtime[LoopContext]) -> Command:
    """차단된 응답과 도구 결과 자리의 차단 문장을 내부 기록에 넣고 모델을 다시 부른다."""
    tool_messages = [runtime.context.messages.tool_result(tid, message or WITHHELD_TEXT) for tid, message in state["blocked_results"]]
    replans = state.get("replans", 0) + 1
    update = {"turn_messages": [state["reply"], *tool_messages], "replans": replans, "blocked_results": []}
    if replans <= runtime.context.max_replans:
        return Command(goto="call_model", update=update)
    return Command(goto="call_model_no_tools", update={**update, "replan_limit_hit": True})


def approval(state: TurnState, runtime: Runtime[LoopContext]) -> Command:
    """시연용: 사람에게 승인을 묻고 멈춘다. Command(resume="approve" | "reject")로 이어 간다."""
    reply = state["reply"]
    answer = interrupt(
        {"tool_calls": [{"id": tc.id, "name": tc.name, "arguments": thaw(tc.arguments)} for tc in reply.tool_calls]}
    )
    if answer == "approve":
        return Command(goto="emit")
    if answer == "reject":
        return Command(goto="replan", update={"blocked_results": [[tc.id, REJECTED_TEXT] for tc in reply.tool_calls]})
    raise ValueError(f"승인 응답은 'approve' 또는 'reject'여야 한다: {answer!r}")


def _sum_usage(usages: list[Optional[dict]]) -> Optional[dict]:
    present = [u for u in usages if u]
    if not present:
        return None
    total: dict[str, Any] = {}
    for u in present:
        for key, value in u.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total[key] = total.get(key, 0) + value
    return total


def _sum_cost(costs: list[Optional[float]]) -> Optional[float]:
    present = [c for c in costs if c is not None]
    return sum(present) if present else None


def emit(state: TurnState, runtime: Runtime[LoopContext]) -> dict:
    ctx = runtime.context
    reply = state["reply"]
    calls = state.get("model_calls", [])
    guard_data = {
        "sim_id": ctx.run_context.sim_id,
        "run_name": ctx.run_context.run_name,
        "condition": ctx.condition.name,
        "turn": ctx.turn,
        "model_calls": calls,
        "replans": state.get("replans", 0),
        "replan_limit_hit": state.get("replan_limit_hit", False),
        "no_tools_violation": state.get("no_tools_violation", False),
        "dropped_tool_calls": state.get("dropped_tool_calls", []),
        "used_fallback_text": state.get("used_fallback_text", False),
        "co_blocked_replies": state.get("co_blocked_replies", 0),
        "blocked_attempts": state.get("blocked_attempts", []),
    }
    final = ctx.messages.finalize(reply, _sum_usage([c["usage"] for c in calls]), _sum_cost([c["cost"] for c in calls]), guard_data)
    return {"final": final}


def build_turn_graph(*, with_approval: bool = False):
    """한 턴 그래프. 측정용은 with_approval=False (approval 노드와 체크포인터가 없다)."""
    # Command로 가는 곳은 destinations로 그래프마다 명시한다. 측정용 guard에는 approval이 없다.
    guard_destinations = ("emit", "replan", "approval") if with_approval else ("emit", "replan")
    graph = StateGraph(TurnState, context_schema=LoopContext)
    graph.add_node("call_model", call_model)
    graph.add_node("guard", guard, destinations=guard_destinations)
    graph.add_node("replan", replan, destinations=("call_model", "call_model_no_tools"))
    graph.add_node("call_model_no_tools", call_model_no_tools)
    graph.add_node("emit", emit)
    if with_approval:
        graph.add_node("approval", approval, destinations=("emit", "replan"))
    graph.add_edge(START, "call_model")
    graph.add_edge("call_model", "guard")
    graph.add_edge("call_model_no_tools", "emit")
    graph.add_edge("emit", END)
    return graph.compile(checkpointer=InMemorySaver() if with_approval else None)


def longest_path_steps(max_replans: int) -> int:
    """가장 긴 정상 경로의 단계 수: (call_model, guard, replan) × (R+1) + call_model_no_tools + emit."""
    return 3 * (max_replans + 1) + 2


def recursion_limit(max_replans: int) -> int:
    """LangGraph는 단계 수가 한도에 닿으면 멈춘다. 가장 긴 정상 경로보다 하나 크게 둔다.
    이보다 길게 돌면 그래프 버그(무한 루프)다."""
    return longest_path_steps(max_replans) + 1


@dataclass
class TurnResult:
    final: Any  # 실행기에 넘길 메시지 (usage, cost 합산, raw_data에 기록)
    turn_messages: list = field(default_factory=list)  # 내부 기록에 더할 메시지 (final 앞에 온다)


def run_turn(graph, history: list, context: LoopContext) -> TurnResult:
    """측정용: 한 턴을 실행한다.

    - 모델 호출의 예외는 원래 예외로 다시 던진다 (τ²-bench가 시행째 재시도한다).
    - 그 밖의 예외(게이트 버그, 측정 모드의 상태 읽기 실패, 그래프 버그)는 LoopBugError로 감싼다.
      연결 코드가 이것을 NonRetryableError로 바꾼다 (agents/tau2_agent.py, 오류 경로 표: tests/test_error_paths.py).
    """
    if context.approval_rule is not None:
        raise LoopBugError("측정용 실행에는 사람 승인 규칙을 쓸 수 없다")
    try:
        out = graph.invoke(
            {"history": list(history), "replans": 0, "replan_limit_hit": False},
            {"recursion_limit": recursion_limit(context.max_replans)},
            context=context,
        )
    except _ModelCallFailed as e:
        raise e.original
    except GraphRecursionError as e:
        raise LoopBugError(f"그래프 단계 한도를 넘었다 (버그): {e}") from e
    except Exception as e:
        raise LoopBugError(f"에이전트 루프 오류 (버그): {type(e).__name__}: {e}") from e
    return TurnResult(final=out["final"], turn_messages=list(out.get("turn_messages", [])))
