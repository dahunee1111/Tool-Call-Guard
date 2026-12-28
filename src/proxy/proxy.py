"""MCP 프록시: 에이전트(MCP 클라이언트)와 실제 도구 서버(upstream) 사이에 선다.

- tools/list: upstream 목록을 그대로 전달한다.
- tools/call: 판정 서비스로 판정한다 (작업 스레드, bridge.run_check).
    허용 → upstream에 전달하고 그 결과를 그대로 돌려준다.
    차단 → upstream에 보내지 않고 is_error 결과로 이유를 돌려준다. 모르는 도구(읽기·쓰기 목록 밖)도 기본은 차단이다.
    승인 필요 → 뼈대에는 승인 대기가 없다. 보내지 않고 is_error로 알린다 (25-27일차).
- 판정 기록은 이벤트 루프 쪽에서, run_check가 돌려준 결과로만 쓴다. 제한 시간으로 버린 작업 스레드의
  결과는 기록되지 않는다.
- 기록할 때 처리 결과도 남긴다. 보내지 않은 호출은 "실행하지 않음", 보낸 호출은 upstream의 답을 받은 뒤에 적는다.

판정 동작(모드, 응답 수준, on_gate_error, on_undecidable, 승인 도구)은 시작할 때 받은 설정이다.
이 모듈은 도메인을 모른다 (tests/test_layering.py). 항공 조립은 proxy.airline.build_airline_proxy.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import mcp.types as types
from mcp.server import Server

from proxy.bridge import run_check
from tool_call_guard.core import ToolCall
from tool_call_guard.service import CheckOutcome, CheckRequestContext, GuardService, ServiceConfig, Verdict

logger = logging.getLogger(__name__)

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
    def record(self, call: ToolCall, context: CheckRequestContext, outcome: CheckOutcome, config: ServiceConfig) -> int | None:
        """호출 하나를 남기고 events 줄의 번호를 준다. 남길 것이 없으면(읽기 호출) None."""

    def result(self, seq: int, result: str) -> None:
        """upstream에 보낸 호출의 결과를 적는다: executed 또는 upstream_error."""


class StoreRecorder:
    """가드 서버와 같은 SQLite 저장소(server.store.Store)에 같은 함수로 남긴다."""

    def __init__(self, store: Any):
        self.store = store

    def record(self, call: ToolCall, context: CheckRequestContext, outcome: CheckOutcome, config: ServiceConfig) -> int | None:
        saved = self.store.record_call(call, context, outcome, config, executor="proxy")
        return saved.seq if saved else None

    def result(self, seq: int, result: str) -> None:
        self.store.record_result(seq, result)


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
        seq = self.recorder.record(call, context, outcome, self.service.config)  # 이벤트 루프 쪽에서만 기록한다

        if outcome.verdict is Verdict.ALLOW:
            # 여기서 예외가 나면 실행됐는지 모른다. 처리 결과를 비워 둔다
            result = await self.upstream.call_tool(params.name, arguments)
            if seq is not None:
                self._record_result(seq, "upstream_error" if result.is_error else "executed")
            return result
        if outcome.verdict is Verdict.BLOCK:
            return _error_result(outcome.message or "")
        return _error_result(APPROVAL_UNAVAILABLE_TEXT)

    def _record_result(self, seq: int, result: str) -> None:
        """이미 실행된 뒤라, 적지 못해도 에이전트에게는 upstream의 답을 준다. 오류로 답하면 같은 쓰기를 다시 보낼 수 있다."""
        try:
            self.recorder.result(seq, result)
        except Exception:
            logger.exception("처리 결과를 기록하지 못했다 (events %s, %s)", seq, result)
