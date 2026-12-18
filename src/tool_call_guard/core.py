"""게이트 라이브러리의 핵심: 호출 표현, 판정 결과, 게이트 인터페이스, 등록기.

이 모듈은 τ²-bench에 의존하지 않는다. 측정용 루프, 가드 서버, MCP 프록시가 같은 코드를 쓴다.

원칙 (CLAUDE.md 게이트 설계 원칙):
- 결정적: 같은 호출과 같은 상태에는 항상 같은 판정. 게이트는 gate_id 순으로 돈다.
- 쓰기 호출만 검사한다. 읽기 호출은 게이트를 거치지 않는다.
- 판정할 수 없으면(상태를 못 읽으면) 허용하고 기록한다.
- 게이트 코드의 다른 예외는 버그다. 허용으로 넘기지 않고 GateBugError로 올려 보낸다.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Generic, Iterable, Mapping, Protocol, TypeVar

S = TypeVar("S", contravariant=True)
StateT = TypeVar("StateT")


class Outcome(str, Enum):
    ALLOW = "allow"
    BLOCK = "block"
    UNDECIDABLE = "undecidable"


class Mode(str, Enum):
    """RECORD: 판정하고 기록만 한다 (조건 A, B). ENFORCE: 차단 판정이면 실행을 막는다 (조건 C, D, E)."""

    RECORD = "record"
    ENFORCE = "enforce"


class StateFailurePolicy(str, Enum):
    """상태 읽기가 실패했을 때(StateUnavailable) 등록기가 할 일. 등록기를 만들 때 반드시 고른다.

    RAISE: 측정용. τ²-bench 안에서는 읽기가 같은 프로세스에서 일어나므로 실패할 이유가 없다.
           실패하면 우리 버그이므로 StateReadFailure로 실행을 멈춘다. 허용으로 넘기면
           "게이트 효과 없음"이 조용히 기록되기 때문이다.
    UNDECIDABLE: 가드 서버와 MCP 프록시용. 원격 읽기는 네트워크 등으로 실패할 수 있으므로
           판정 불가로 허용하고 기록한다.
    """

    RAISE = "raise"
    UNDECIDABLE = "undecidable"


class UndecidableSource(str, Enum):
    """판정 불가가 어디서 왔는가. 결과표에서 따로 센다."""

    GATE = "gate"  # 게이트가 스스로 판정 불가를 냈다 (정책이 모호함, 필요한 항목이 없음 등)
    STATE_UNAVAILABLE = "state_unavailable"  # 상태 읽기 실패를 등록기가 판정 불가로 바꿨다


class StateUnavailable(Exception):
    """상태 읽기 구현체가 데이터를 가져오지 못했다. 처리는 등록기의 StateFailurePolicy가 정한다.

    게이트는 이 예외를 잡지 않는다. 잡아서 삼키면 등록기가 GateBugError로 멈춘다.
    """


class GateBugError(Exception):
    """게이트 코드에서 예상하지 못한 예외가 났거나 게이트가 약속을 어겼다. 실행을 멈춰야 한다."""


class StateReadFailure(GateBugError):
    """측정 모드(StateFailurePolicy.RAISE)에서 상태 읽기가 실패했다. 실행을 멈춰야 한다."""


class GateResultError(ValueError):
    """판정 결과에 필요한 항목이 빠졌다."""


class RegistryError(ValueError):
    """게이트 등록이 규칙에 맞지 않는다."""


def deep_freeze(value: Any) -> Any:
    """중첩 값까지 바꿀 수 없게 만든다. 사전은 읽기 전용 사전으로, 목록은 튜플로 바꾼다.

    게이트가 인자나 facts의 안쪽 값을 바꾸려 하면 TypeError/AttributeError가 나고,
    등록기가 이를 GateBugError로 올려 보낸다. 원본은 복사해 두므로 호출한 쪽의 값도 보호된다.
    """
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): deep_freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(deep_freeze(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(deep_freeze(v) for v in value)
    return copy.deepcopy(value)


def thaw(value: Any) -> Any:
    """deep_freeze의 반대. JSON으로 바꿀 때(지문, 판정 기록) 보통 사전과 목록으로 되돌린다."""
    if isinstance(value, Mapping):
        return {k: thaw(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [thaw(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((thaw(v) for v in value), key=repr)
    return value


def _freeze_mapping(value: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return deep_freeze(dict(value or {}))


@dataclass(frozen=True)
class StateRead:
    """상태 조회 한 번 (판정 기록용). 도메인별 상태 읽기 구현체가 남긴다."""

    method: str
    key: tuple[str, ...]
    found: bool


@dataclass(frozen=True)
class ToolCall:
    """에이전트가 제안한 도구 호출. τ²-bench나 MCP의 호출을 이 형태로 바꿔서 넘긴다."""

    name: str
    arguments: Mapping[str, Any]
    call_id: str | None = None

    def __post_init__(self) -> None:
        # 중첩 값까지 읽기 전용으로 복사해 둔다. 게이트가 인자를 바꿀 수 없으므로
        # 뒤에 도는 게이트와 지문은 항상 처음 제안된 호출을 본다.
        object.__setattr__(self, "arguments", _freeze_mapping(self.arguments))

    def fingerprint(self) -> str:
        """도구 이름과 인자로 만든 지문. 같은 호출이 반복 차단됐는지 세는 데 쓴다."""
        canonical = json.dumps(
            {"name": self.name, "arguments": thaw(self.arguments)},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class GateResult:
    """게이트 하나가 호출 하나에 대해 내린 판정."""

    gate_id: str
    outcome: Outcome
    rule_refs: tuple[str, ...]
    reason: str | None = None
    hint: str | None = None
    facts: Mapping[str, Any] = field(default_factory=dict)
    undecidable_reason: str | None = None
    undecidable_source: UndecidableSource | None = None  # 판정 불가면 비워 둬도 GATE로 채운다

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_refs", tuple(self.rule_refs))
        object.__setattr__(self, "facts", _freeze_mapping(self.facts))
        if not self.gate_id:
            raise GateResultError("gate_id가 비어 있다")
        if self.outcome is Outcome.BLOCK:
            if not self.reason or not self.hint:
                raise GateResultError(f"{self.gate_id}: 차단에는 이유(reason)와 수정 힌트(hint)가 모두 있어야 한다")
        elif self.reason or self.hint:
            raise GateResultError(f"{self.gate_id}: 이유와 힌트는 차단에만 쓴다")
        if self.outcome is Outcome.UNDECIDABLE:
            if not self.undecidable_reason:
                raise GateResultError(f"{self.gate_id}: 판정 불가에는 사유(undecidable_reason)가 있어야 한다")
            if self.undecidable_source is None:
                object.__setattr__(self, "undecidable_source", UndecidableSource.GATE)
            object.__setattr__(self, "undecidable_source", UndecidableSource(self.undecidable_source))
        elif self.undecidable_reason or self.undecidable_source is not None:
            raise GateResultError(f"{self.gate_id}: 판정 불가 사유와 출처는 판정 불가에만 쓴다")

    @classmethod
    def allow(cls, gate_id: str, rule_refs: Iterable[str], facts: Mapping[str, Any] | None = None) -> "GateResult":
        return cls(gate_id, Outcome.ALLOW, tuple(rule_refs), facts=facts or {})

    @classmethod
    def block(
        cls,
        gate_id: str,
        rule_refs: Iterable[str],
        *,
        reason: str,
        hint: str,
        facts: Mapping[str, Any] | None = None,
    ) -> "GateResult":
        return cls(gate_id, Outcome.BLOCK, tuple(rule_refs), reason=reason, hint=hint, facts=facts or {})

    @classmethod
    def undecidable(
        cls,
        gate_id: str,
        rule_refs: Iterable[str],
        *,
        why: str,
        facts: Mapping[str, Any] | None = None,
    ) -> "GateResult":
        return cls(gate_id, Outcome.UNDECIDABLE, tuple(rule_refs), facts=facts or {}, undecidable_reason=why)


class Gate(Protocol[S]):
    """게이트 하나. check()는 상태를 읽기만 하고, 같은 입력에는 같은 결과를 돌려줘야 한다.

    version은 게이트 판정 로직을 바꿀 때마다 올린다. 게이트 묶음 지문에 들어간다.
    """

    gate_id: str
    version: int
    tool_names: frozenset[str]
    rule_refs: tuple[str, ...]

    def check(self, call: ToolCall, state: S) -> GateResult: ...


@dataclass(frozen=True)
class Decision:
    """호출 하나에 대한 종합 판정. 차단 결과가 하나라도 있으면 차단이다."""

    call: ToolCall
    results: tuple[GateResult, ...]
    checked: bool  # False면 쓰기 호출이 아니어서 게이트를 거치지 않았다

    @property
    def blocked(self) -> bool:
        return any(r.outcome is Outcome.BLOCK for r in self.results)

    @property
    def blocking_results(self) -> tuple[GateResult, ...]:
        return tuple(r for r in self.results if r.outcome is Outcome.BLOCK)

    @property
    def undecidable_results(self) -> tuple[GateResult, ...]:
        return tuple(r for r in self.results if r.outcome is Outcome.UNDECIDABLE)


class _FailureWatchingState:
    """상태 읽기 구현체를 감싸, 게이트가 StateUnavailable을 받았는지 기록한다.

    게이트가 이 예외를 잡아 삼키고 결과를 돌려주면, 측정 모드에서도 읽기 실패가 숨는다.
    등록기는 이 기록으로 그런 게이트를 찾아 GateBugError로 멈춘다.
    """

    def __init__(self, inner: Any):
        self._inner = inner
        self.failure: StateUnavailable | None = None

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def watched(*args: Any, **kwargs: Any) -> Any:
            try:
                return attr(*args, **kwargs)
            except StateUnavailable as e:
                self.failure = e
                raise

        return watched


class GateRegistry(Generic[StateT]):
    """게이트를 모아 두고 호출마다 해당 게이트를 돌린다."""

    def __init__(self, write_tools: Iterable[str], *, on_state_unavailable: StateFailurePolicy):
        self._write_tools = frozenset(write_tools)
        if not self._write_tools:
            raise RegistryError("쓰기 도구 목록이 비어 있다")
        self._on_state_unavailable = StateFailurePolicy(on_state_unavailable)
        self._gates: dict[str, Gate[StateT]] = {}

    @property
    def on_state_unavailable(self) -> StateFailurePolicy:
        return self._on_state_unavailable

    @property
    def write_tools(self) -> frozenset[str]:
        return self._write_tools

    def register(self, gate: Gate[StateT]) -> None:
        if gate.gate_id in self._gates:
            raise RegistryError(f"이미 등록된 gate_id: {gate.gate_id}")
        if not gate.tool_names:
            raise RegistryError(f"{gate.gate_id}: 검사할 도구가 없다")
        not_write = sorted(set(gate.tool_names) - self._write_tools)
        if not_write:
            raise RegistryError(f"{gate.gate_id}: 쓰기 도구가 아닌 곳에 등록할 수 없다: {not_write}")
        self._gates[gate.gate_id] = gate

    def gates_for(self, tool_name: str) -> list[Gate[StateT]]:
        return [self._gates[gid] for gid in sorted(self._gates) if tool_name in self._gates[gid].tool_names]

    def evaluate(self, call: ToolCall, state: StateT) -> Decision:
        if call.name not in self._write_tools:
            return Decision(call=call, results=(), checked=False)
        results = []
        for gate in self.gates_for(call.name):
            watched = _FailureWatchingState(state)
            try:
                result = gate.check(call, watched)  # type: ignore[arg-type]
            except StateUnavailable as e:
                if self._on_state_unavailable is StateFailurePolicy.RAISE:
                    raise StateReadFailure(
                        f"측정 모드에서 상태 읽기가 실패했다 (게이트 {gate.gate_id}): {e}"
                    ) from e
                result = GateResult(
                    gate.gate_id,
                    Outcome.UNDECIDABLE,
                    gate.rule_refs,
                    undecidable_reason=f"state unavailable: {e}",
                    undecidable_source=UndecidableSource.STATE_UNAVAILABLE,
                )
            except Exception as e:  # 게이트 버그: 허용으로 넘기지 않는다
                raise GateBugError(f"게이트 {gate.gate_id}에서 예외가 났다: {type(e).__name__}: {e}") from e
            else:
                if watched.failure is not None:
                    raise GateBugError(
                        f"게이트 {gate.gate_id}가 StateUnavailable을 잡아 삼켰다: {watched.failure}"
                    )
                if isinstance(result, GateResult) and result.undecidable_source is UndecidableSource.STATE_UNAVAILABLE:
                    raise GateBugError(f"게이트 {gate.gate_id}가 상태 읽기 실패 출처를 직접 붙였다")
            if not isinstance(result, GateResult) or result.gate_id != gate.gate_id:
                raise GateBugError(f"게이트 {gate.gate_id}가 잘못된 결과를 돌려줬다: {result!r}")
            results.append(result)
        return Decision(call=call, results=tuple(results), checked=True)

    def fingerprint(self) -> str:
        """등록된 게이트 묶음의 지문. 정렬한 'gate_id@version' 목록의 해시다."""
        items = sorted(f"{gid}@{gate.version}" for gid, gate in self._gates.items())
        return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()
