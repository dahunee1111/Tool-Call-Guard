"""가드 서버와 MCP 프록시가 같이 쓰는 판정 서비스.

판정 로직은 여기에 없다. 등록기(GateRegistry)가 판정하고, 이 모듈은 다음만 한다:
1. 호출 하나를 등록기에 넘긴다 (상태는 주입받은 상태 읽기 구현체에서 읽는다).
2. 판정 기록(DecisionRecord)을 만든다. 측정과 같은 형식이고, 출처는 live 또는 replay다.
3. 설정에 따라 응답을 정한다: 허용 / 차단 / 사람 승인 필요.

측정 루프(agents.graph)는 이 모듈을 쓰지 않는다. 그래서 여기의 설정(on_gate_error, on_undecidable,
승인 도구 목록)은 측정에 영향이 없다.

기본값이 다른 두 실패 (docs/design.md 6절):
- 상태 읽기 실패(StateUnavailable): 등록기가 판정 불가로 바꾼다. 기본은 허용(on_undecidable="allow").
  원격 데이터 소스가 잠깐 안 되는 것은 정상 운영에서도 생기는 일이고, 그때마다 막으면 서비스가 멈춘다.
- 게이트 예외(GateBugError): 우리 코드의 버그다. 기본은 차단(on_gate_error="fail_closed").
  버그가 어떤 호출에서 나는지 모르므로, 허용하면 정책 위반 쓰기가 버그를 통해 그대로 지나간다.
"""

from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, Generic, TypeVar

from tool_call_guard.core import Decision, GateBugError, GateRegistry, Mode, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block
from tool_call_guard.log import SERVICE_CONDITION, DecisionRecord, RecordSource, RunContext, make_record

StateT = TypeVar("StateT")

# 게이트가 예외로 돌지 못해 막았을 때 보내는 문장 (영어: 에이전트가 읽는다). 내부 오류 내용은 넣지 않는다.
GUARD_ERROR_TEXT = "This tool call was blocked because the policy check could not be completed. It was not executed."
# 읽기 목록에도 쓰기 목록에도 없는 도구를 막았을 때 보내는 문장
UNKNOWN_TOOL_TEXT = "This tool is not on the guard's list of known tools, so the call was blocked. It was not executed."


class OnGateError(str, Enum):
    FAIL_CLOSED = "fail_closed"  # 막는다 (기본)
    FAIL_OPEN = "fail_open"  # 허용한다


class OnUndecidable(str, Enum):
    ALLOW = "allow"  # 허용하고 기록한다 (기본)
    NEEDS_APPROVAL = "needs_approval"  # 사람 승인 대기열로 보낸다


class OnUnknownTool(str, Enum):
    BLOCK = "block"  # 막고 기록한다 (기본)
    FORWARD = "forward"  # 검사 없이 허용하고 기록한다


class Verdict(str, Enum):
    ALLOW = "allow"
    BLOCK = "block"
    NEEDS_APPROVAL = "needs_approval"


class ServiceConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ServiceConfig:
    """서비스 설정. 검사를 받는 쪽(요청)이 아니라 운영자가 정한다."""

    mode: Mode = Mode.ENFORCE
    feedback_level: FeedbackLevel = FeedbackLevel.WITH_HINT
    on_gate_error: OnGateError = OnGateError.FAIL_CLOSED
    on_undecidable: OnUndecidable = OnUndecidable.ALLOW
    approval_tools: frozenset[str] = frozenset()  # 허용 판정이어도 사람 승인을 받을 쓰기 도구
    on_unknown_tool: OnUnknownTool = OnUnknownTool.BLOCK
    source: RecordSource = RecordSource.LIVE

    def __post_init__(self) -> None:
        for name, enum in (
            ("mode", Mode), ("feedback_level", FeedbackLevel), ("on_gate_error", OnGateError),
            ("on_undecidable", OnUndecidable), ("on_unknown_tool", OnUnknownTool), ("source", RecordSource),
        ):
            object.__setattr__(self, name, enum(getattr(self, name)))
        object.__setattr__(self, "approval_tools", frozenset(self.approval_tools))
        if self.source is RecordSource.MEASUREMENT:
            raise ServiceConfigError("판정 서비스의 기록 출처는 live 또는 replay다 (measurement는 측정 루프만 쓴다)")


# 서버와 프록시의 설정 파일에서 받는 판정 동작 항목 (source는 실행 방식이 정한다)
SERVICE_CONFIG_KEYS = ("mode", "feedback_level", "on_gate_error", "on_undecidable", "approval_tools", "on_unknown_tool")


@dataclass(frozen=True)
class CheckRequestContext:
    """요청이 주는 맥락. 판정 동작을 바꾸는 값은 들어 있지 않다."""

    run_name: str
    session_id: str
    task_id: str = ""
    turn: int | None = None


@dataclass(frozen=True)
class CheckOutcome:
    verdict: Verdict
    checked: bool  # 쓰기 호출이라 게이트를 거쳤는가
    decision: Decision | None  # 게이트 예외면 None
    record: DecisionRecord | None  # 쓰기 호출이고 게이트가 끝까지 돌았을 때만 있다
    message: str | None  # 막았을 때 에이전트에게 보낼 문장
    approval_reasons: tuple[str, ...] = ()  # "tool", "undecidable"
    guard_error: str | None = None  # 게이트 예외 요약 (응답에는 내보내지 않는다)
    guard_error_detail: str | None = field(default=None, repr=False)  # 내부 기록용 traceback
    unknown_tool: bool = False  # 읽기 목록에도 쓰기 목록에도 없는 도구


class GuardService(Generic[StateT]):
    """판정 서비스. 상태 읽기 구현체는 호출마다 state_factory로 새로 만든다 (조회 기록을 호출별로 남기려고).

    state_factory는 AirlineStateReader처럼 게이트가 읽는 객체를 돌려준다. 그 아래에서 데이터를 어떻게
    읽는지(가짜 사전, MCP 읽기 도구 등)는 여기서 알 필요가 없다.
    """

    def __init__(
        self,
        registry: GateRegistry[StateT],
        state_factory: Callable[[], StateT],
        config: ServiceConfig,
        *,
        read_tools: frozenset[str],
        our_commit: str | None = None,
        record_reads: Callable[[StateT], tuple[StateT, Callable[[], list]]] | None = None,
    ):
        if registry.on_state_unavailable is not StateFailurePolicy.UNDECIDABLE:
            raise ServiceConfigError("가드 서버와 프록시의 등록기는 StateFailurePolicy.UNDECIDABLE이어야 한다")
        unknown = sorted(config.approval_tools - registry.write_tools)
        if unknown:
            raise ServiceConfigError(f"승인 도구 목록에 쓰기 도구가 아닌 것이 있다: {unknown}")
        read_tools = frozenset(read_tools)
        overlap = sorted(read_tools & registry.write_tools)
        if overlap:
            raise ServiceConfigError(f"읽기 목록과 쓰기 목록에 같이 있는 도구: {overlap}")
        self.registry = registry
        self.read_tools = read_tools
        self.config = config
        self.our_commit = our_commit
        self._state_factory = state_factory
        self._record_reads = record_reads

    @property
    def gate_set_fingerprint(self) -> str:
        return self.registry.fingerprint()

    def check(self, call: ToolCall, context: CheckRequestContext) -> CheckOutcome:
        if call.name in self.read_tools:
            # 읽기 호출: 게이트를 거치지 않고 기록하지 않는다
            return CheckOutcome(Verdict.ALLOW, checked=False, decision=None, record=None, message=None)
        if call.name not in self.registry.write_tools:
            return self._unknown_tool()

        state = self._state_factory()
        reads: Callable[[], list] = list
        if self._record_reads is not None:
            state, reads = self._record_reads(state)
        try:
            decision = self.registry.evaluate(call, state)
        except GateBugError as e:
            return self._on_gate_error(e)

        cfg = self.config
        enforced = cfg.mode is Mode.ENFORCE and decision.blocked
        message = render_block(decision, cfg.feedback_level) if enforced else None
        record = make_record(
            decision,
            RunContext(context.run_name, SERVICE_CONDITION, context.task_id, context.session_id, cfg.source),
            mode=cfg.mode,
            gate_set_fingerprint=self.gate_set_fingerprint,
            state_reads=reads(),
            feedback_level=cfg.feedback_level if enforced else None,
            message_sent=message,
            turn=context.turn,
            our_commit=self.our_commit,
            recorded_at=datetime.now(timezone.utc),
        )
        if enforced:
            return CheckOutcome(Verdict.BLOCK, True, decision, record, message)

        # 허용 판정(또는 기록 모드): 사람 승인이 필요한가. 기록 모드는 실행에 끼어들지 않으므로 승인도 묻지 않는다.
        reasons: list[str] = []
        if cfg.mode is Mode.ENFORCE:
            if call.name in cfg.approval_tools:
                reasons.append("tool")
            if decision.undecidable_results and cfg.on_undecidable is OnUndecidable.NEEDS_APPROVAL:
                reasons.append("undecidable")
        verdict = Verdict.NEEDS_APPROVAL if reasons else Verdict.ALLOW
        return CheckOutcome(verdict, True, decision, record, None, approval_reasons=tuple(reasons))

    def _unknown_tool(self) -> CheckOutcome:
        """모르는 도구: 새로 생긴 쓰기 도구일 수 있으므로 기본은 막는다. 기록 모드는 끼어들지 않는다.

        게이트를 돌지 않았으므로 판정 기록(DecisionRecord)은 없다. 호출한 쪽이 따로 기록한다.
        """
        block = self.config.on_unknown_tool is OnUnknownTool.BLOCK and self.config.mode is Mode.ENFORCE
        if block:
            return CheckOutcome(Verdict.BLOCK, False, None, None, UNKNOWN_TOOL_TEXT, unknown_tool=True)
        return CheckOutcome(Verdict.ALLOW, False, None, None, None, unknown_tool=True)

    def _on_gate_error(self, e: GateBugError) -> CheckOutcome:
        return self.error_outcome(f"{type(e).__name__}: {e}", "".join(traceback.format_exception(e)))

    def error_outcome(self, summary: str, detail: str | None = None) -> CheckOutcome:
        """판정이 끝까지 돌지 못했을 때의 응답 (on_gate_error 설정). 게이트 예외와, 프록시의 판정 제한 시간 초과가 쓴다."""
        if self.config.on_gate_error is OnGateError.FAIL_CLOSED:
            return CheckOutcome(
                Verdict.BLOCK, True, None, None, GUARD_ERROR_TEXT, guard_error=summary, guard_error_detail=detail
            )
        return CheckOutcome(Verdict.ALLOW, True, None, None, None, guard_error=summary, guard_error_detail=detail)
