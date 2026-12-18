"""MCP 프록시: 에이전트(MCP 클라이언트)와 실제 도구 서버(upstream) 사이에 선다.

- tools/list: upstream 목록을 그대로 전달한다.
- tools/call: 판정 서비스로 판정한다 (작업 스레드, bridge.run_check).
    허용 → upstream에 전달하고 그 결과를 그대로 돌려준다.
    차단 → upstream에 보내지 않고 is_error 결과로 이유를 돌려준다. 모르는 도구(읽기·쓰기 목록 밖)도 기본은 차단이다.
    승인 필요 → 뼈대에는 승인 대기가 없다. 보내지 않고 is_error로 알린다 (25-27일차).
- 판정 기록은 이벤트 루프 쪽에서, run_check가 돌려준 결과로만 쓴다. 제한 시간으로 버린 작업 스레드의
  결과는 기록되지 않는다.

판정 동작(모드, 응답 수준, on_gate_error, on_undecidable, 승인 도구)은 시작할 때 받은 설정이다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

import mcp.types as types
from mcp.server import Server

from proxy.airline_upstream import AirlineUpstreamReader
from proxy.bridge import run_check, sync_caller
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.core import ToolCall
from tool_call_guard.log import DecisionRecord
from tool_call_guard.service import CheckOutcome, CheckRequestContext, GuardService, ServiceConfig, Verdict

# 승인이 필요한데 프록시가 사람에게 물을 수 없을 때 에이전트에게 보내는 문장 (영어)
APPROVAL_UNAVAILABLE_TEXT = "This tool call requires human approval, which is not available here. It was not executed."


@dataclass(frozen=True)
class ProxyConfig:
    run_name: str
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    read_timeout: float = 5.0  # 읽기 한 번
    check_timeout: float = 15.0  # 판정 전체

    def __post_init__(self) -> None:
        if not self.run_name:
            raise ValueError("run_name이 필요하다")
        if not 0 < self.read_timeout < self.check_timeout:
            raise ValueError("0 < read_timeout < check_timeout이어야 한다")


class Recorder(Protocol):
    def decision(self, record: DecisionRecord, verdict: str) -> None: ...
    def guard_error(self, entry: dict[str, Any]) -> None: ...
    def unknown_tool(self, entry: dict[str, Any]) -> None: ...


class StoreRecorder:
    """가드 서버와 같은 SQLite 저장소(server.store.Store)에 남긴다. decisions 표의 열은 DecisionRecord 필드다."""

    def __init__(self, store: Any):
        self.store = store

    def decision(self, record: DecisionRecord, verdict: str) -> None:
        self.store.add_decision(record, verdict)

    def guard_error(self, entry: dict[str, Any]) -> None:
        self.store.add_guard_error(**entry)

    def unknown_tool(self, entry: dict[str, Any]) -> None:
        self.store.add_unknown_tool_call(**entry)


def _error_result(text: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=True)


class GuardProxy:
    def __init__(self, upstream: Any, service: GuardService, config: ProxyConfig, recorder: Recorder):
        self.upstream = upstream
        self.service = service
        self.config = config
        self.recorder = recorder

    def server(self, name: str = "tool-call-guard-proxy") -> Server:
        return Server(name, on_list_tools=self._list_tools, on_call_tool=self._call_tool)

    async def _list_tools(self, ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        result = await self.upstream.list_tools(cursor=params.cursor if params else None)
        return types.ListToolsResult(tools=result.tools, next_cursor=result.next_cursor)

    async def _call_tool(self, ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        arguments = dict(params.arguments or {})
        request_id = getattr(ctx, "request_id", None)
        call = ToolCall(params.name, arguments, None if request_id is None else str(request_id))
        context = CheckRequestContext(self.config.run_name, self.config.session_id)
        outcome = await run_check(self.service, call, context, check_timeout=self.config.check_timeout)
        self._record(call, outcome)  # 이벤트 루프 쪽에서만 기록한다

        if outcome.verdict is Verdict.ALLOW:
            return await self.upstream.call_tool(params.name, arguments)
        if outcome.verdict is Verdict.BLOCK:
            return _error_result(outcome.message or "")
        return _error_result(APPROVAL_UNAVAILABLE_TEXT)

    def _record(self, call: ToolCall, outcome: CheckOutcome) -> None:
        if outcome.guard_error is not None:
            self.recorder.guard_error({
                "run_name": self.config.run_name, "session_id": self.config.session_id,
                "tool_name": call.name, "call_id": call.call_id, "arguments": call.arguments,
                "error": outcome.guard_error, "detail": outcome.guard_error_detail,
                "on_gate_error": self.service.config.on_gate_error.value, "verdict": outcome.verdict.value,
            })
        if outcome.unknown_tool:
            cfg = self.service.config
            self.recorder.unknown_tool({
                "run_name": self.config.run_name, "session_id": self.config.session_id,
                "tool_name": call.name, "call_id": call.call_id, "arguments": call.arguments,
                "on_unknown_tool": cfg.on_unknown_tool.value, "mode": cfg.mode.value, "verdict": outcome.verdict.value,
            })
        if outcome.record is not None:
            self.recorder.decision(outcome.record, outcome.verdict.value)


def build_airline_proxy(
    upstream: Any,
    service_config: ServiceConfig,
    proxy_config: ProxyConfig,
    recorder: Recorder,
    *,
    gates: Iterable[Any] | None = None,
    our_commit: str | None = None,
) -> GuardProxy:
    """항공 upstream용 프록시. 상태는 upstream의 읽기 도구로 읽는다 (서버와 같은 build_airline_service)."""
    caller = sync_caller(AirlineUpstreamReader(upstream), read_timeout=proxy_config.read_timeout)
    service = build_airline_service(caller, service_config, gates=gates, our_commit=our_commit)
    return GuardProxy(upstream, service, proxy_config, recorder)
