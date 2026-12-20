"""τ²-bench 연결: 가드가 붙은 LangGraph 에이전트, 팩토리, 등록 (9번 3단계).

- τ²-bench 원본은 고치지 않는다. 공개된 `registry.register_agent_factory()`로 등록한다.
- 실행 설정(조건, 게이트 묶음, 판정 기록 경로 등)은 실행 스크립트(eval.run_tau2)가 `configure()`로
  넣는다. τ²-bench는 팩토리에 모델 이름과 인자, 과제만 넘겨 주기 때문이다.
- τ²-bench는 시행을 같은 프로세스의 스레드에서 돌린다. 등록과 설정은 그 프로세스 안에서만 보인다.
  그래서 실행 스크립트는 `--workers`(여러 프로세스)를 거부한다.
- 시도마다 에이전트 객체를 새로 만든다 (API 장애로 재시도할 때도). 객체마다 sim_id를 만든다.
"""

import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from tau2.agent.base.llm_config import LLMConfigMixin
from tau2.agent.base_agent import HalfDuplexAgent, ValidAgentInputMessage, is_valid_agent_history_message
from tau2.agent.llm_agent import AGENT_INSTRUCTION, SYSTEM_PROMPT, LLMAgentState
from tau2.data_model.message import AssistantMessage, Message, MultiToolMessage, SystemMessage, UserMessage
from tau2.registry import registry as tau2_registry
from tau2.utils.errors import NonRetryableError
from tau2.utils.llm_utils import generate

from agents.graph import CONDITIONS, DEFAULT_MAX_REPLANS, LoopBugError, LoopContext, build_turn_graph, run_turn
from agents.policy_reminders import build_addendum
from agents.tau2_messages import TAU2_MESSAGES
from agents.tau2_state import tau2_airline_state
from tool_call_guard.airline.state import record_airline_reads
from tool_call_guard.core import GateRegistry, StateFailurePolicy
from tool_call_guard.log import DecisionLog, RunContext

AGENT_NAME = "tcg_langgraph"
IMPLEMENTED_CONDITIONS = ("A", "B", "C", "D", "E")


@dataclass(frozen=True)
class RunSettings:
    run_name: str
    condition: str
    registry: GateRegistry
    decision_log_path: Path
    our_commit: Optional[str]
    max_replans: int = DEFAULT_MAX_REPLANS

    def __post_init__(self) -> None:
        if self.condition not in IMPLEMENTED_CONDITIONS:
            raise ValueError(f"구현된 조건이 아니다: {self.condition} (가능: {', '.join(IMPLEMENTED_CONDITIONS)})")
        if self.registry.on_state_unavailable is not StateFailurePolicy.RAISE:
            raise ValueError("측정 실행의 등록기는 StateFailurePolicy.RAISE여야 한다")
        if self.max_replans < 0:
            raise ValueError("max_replans는 0 이상이어야 한다")


_settings: Optional[RunSettings] = None
_settings_lock = threading.Lock()
_graph = build_turn_graph()  # 측정용 (승인 경로 없음). 컴파일한 그래프는 여러 스레드가 함께 쓴다.


def configure(settings: Optional[RunSettings]) -> None:
    global _settings
    with _settings_lock:
        _settings = settings


def current_settings() -> RunSettings:
    with _settings_lock:
        if _settings is None:
            raise NonRetryableError(f"{AGENT_NAME}: 실행 설정이 없다. eval.run_tau2로 실행해야 한다.")
        return _settings


class GuardedLangGraphAgent(LLMConfigMixin, HalfDuplexAgent[LLMAgentState]):
    def __init__(self, tools, domain_policy: str, llm: str, llm_args: Optional[dict] = None, *, task_id: str, settings: RunSettings):
        super().__init__(tools=tools, domain_policy=domain_policy, llm=llm, llm_args=llm_args)
        if not task_id:
            raise NonRetryableError(f"{AGENT_NAME}: 과제 ID를 받지 못했다")
        self.settings = settings
        self.condition = CONDITIONS[settings.condition]
        self.sim_id = uuid.uuid4().hex
        self.run_context = RunContext(settings.run_name, settings.condition, str(task_id), self.sim_id)
        self.state_reader = tau2_airline_state(tools)
        # 조건 B만: 시스템 프롬프트 끝에 붙일 정책 인용 (agents/policy_reminders.py). 객체를 만들 때 한 번 만든다.
        self.prompt_addendum = build_addendum(domain_policy) if self.condition.prompt_addendum else None
        self.decision_log = DecisionLog(settings.decision_log_path)
        self.turn = 0

    @property
    def system_prompt(self) -> str:
        # 조건 A, C, D, E는 τ²-bench 내장 에이전트(llm_agent)와 같은 시스템 프롬프트를 쓴다.
        # 조건 B는 그 뒤(</policy> 다음 줄)에 정책 인용을 붙인다. 그 밖에는 A와 같다.
        base = SYSTEM_PROMPT.format(domain_policy=self.domain_policy, agent_instruction=AGENT_INSTRUCTION)
        return base if self.prompt_addendum is None else base + "\n" + self.prompt_addendum

    def get_init_state(self, message_history: Optional[list[Message]] = None) -> LLMAgentState:
        message_history = message_history or []
        if not all(is_valid_agent_history_message(m) for m in message_history):
            raise NonRetryableError("에이전트 기록에는 AssistantMessage, UserMessage, ToolMessage만 올 수 있다")
        return LLMAgentState(
            system_messages=[SystemMessage(role="system", content=self.system_prompt)],
            messages=list(message_history),
        )

    def call_model(self, messages: list, use_tools: bool) -> AssistantMessage:
        """모델 호출 함수. API 호출(generate)만 둔다.

        그래프는 이 함수에서 난 예외를 모두 모델 장애로 보고 τ²-bench 재시도에 맡긴다.
        메시지를 만들거나 결과를 바꾸는 우리 로직은 여기에 넣지 않는다.
        `self.llm_args`는 호출할 때 읽는다 (τ²-bench가 set_seed로 seed를 넣기 때문).

        도구 없는 호출(재계획 한도 초과)도 `tools`는 그대로 보내고 `tool_choice="none"`만 바꾼다.
        Claude 문서가 한 요청에서 도구를 끄는 방법으로 이것을 권하고(preserved thinking), 도구 정의와
        시스템 프롬프트의 캐시도 유지된다. 대화에 이미 도구 호출 블록이 있으므로 tools를 빼지 않는다.
        """
        return generate(
            model=self.llm,
            messages=messages,
            tools=self.tools,
            tool_choice=None if use_tools else "none",
            call_name="agent_response",
            **self.llm_args,
        )

    def _prepare(self, message: ValidAgentInputMessage, state: LLMAgentState) -> tuple[list, LoopContext]:
        if isinstance(message, UserMessage) and message.is_audio:
            raise ValueError("음성 메시지는 다루지 않는다")
        if isinstance(message, MultiToolMessage):
            state.messages.extend(message.tool_messages)
        else:
            state.messages.append(message)
        self.turn += 1
        context = LoopContext(
            condition=self.condition,
            registry=self.settings.registry,
            state_reader=self.state_reader,
            model=self.call_model,
            run_context=self.run_context,
            record_reads=record_airline_reads,
            messages=TAU2_MESSAGES,
            decision_log=self.decision_log,
            our_commit=self.settings.our_commit,
            turn=self.turn,
            max_replans=self.settings.max_replans,
        )
        return state.system_messages + state.messages, context

    def generate_next_message(
        self, message: ValidAgentInputMessage, state: LLMAgentState
    ) -> tuple[AssistantMessage, LLMAgentState]:
        try:
            history, context = self._prepare(message, state)
        except NonRetryableError:
            raise
        except Exception as e:
            raise NonRetryableError(f"{AGENT_NAME}: 입력 메시지 처리 오류 (버그): {type(e).__name__}: {e}") from e

        # 모델 장애는 원래 예외 그대로 나간다 (τ²-bench가 재시도). 그래프의 버그(LoopBugError)는
        # 여기서 NonRetryableError로 바꾼다. 메시지는 그대로 둔다 (오류 경로 표: tests/test_error_paths.py).
        try:
            result = run_turn(_graph, history, context)
        except LoopBugError as e:
            raise NonRetryableError(str(e)) from e

        try:
            state.messages.extend(result.turn_messages)  # 차단된 시도와 차단 문장: 다음 턴에도 남긴다
            state.messages.append(result.final)
        except Exception as e:
            raise NonRetryableError(f"{AGENT_NAME}: 상태 갱신 오류 (버그): {type(e).__name__}: {e}") from e
        return result.final, state


def create_guarded_agent(tools, domain_policy, **kwargs) -> GuardedLangGraphAgent:
    """τ²-bench가 부르는 팩토리. 실행 설정은 configure()로 미리 넣어 둔다."""
    settings = current_settings()
    task = kwargs.get("task")
    return GuardedLangGraphAgent(
        tools=tools,
        domain_policy=domain_policy,
        llm=kwargs.get("llm"),
        llm_args=kwargs.get("llm_args"),
        task_id=str(task.id) if task is not None else "",
        settings=settings,
    )


def register() -> None:
    """τ²-bench 등록기에 에이전트를 등록한다. 여러 번 불러도 한 번만 등록된다."""
    if tau2_registry.get_agent_factory(AGENT_NAME) is None:
        tau2_registry.register_agent_factory(create_guarded_agent, AGENT_NAME)
