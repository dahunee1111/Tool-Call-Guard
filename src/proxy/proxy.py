"""MCP 프록시: 에이전트(MCP 클라이언트)와 실제 도구 서버(upstream) 사이에 선다.

- tools/list: upstream 목록을 그대로 전달한다.
- tools/call: 판정 서비스로 판정한다 (작업 스레드, bridge.run_check).
    허용 → upstream에 전달하고 그 결과를 그대로 돌려준다.
    차단 → upstream에 보내지 않고 is_error 결과로 이유를 돌려준다. 모르는 도구(읽기·쓰기 목록 밖)도 기본은 차단이다.
    승인 필요 → 승인 항목을 남기고 사람이 정할 때까지 기다린다. 승인되면 다시 판정한 뒤 전달하고,
    거절이나 만료이면 보내지 않고 is_error로 알린다 (docs/design-site.md 결정 11 보충).
- 판정 기록은 run_check가 돌려준 결과로만 쓴다. 제한 시간으로 버린 작업 스레드의 결과는 기록되지 않는다.
- 저장소는 작업 스레드에서만 부른다 (_store). 잠드는 것은 이벤트 루프에서 한다. 그래서 기다리는 호출이 있어도
  다른 호출이 처리된다.
- 기록할 때 처리 결과도 남긴다. 보내지 않은 호출은 "실행하지 않음", 보낸 호출은 upstream의 답을 받은 뒤에 적는다.

판정 동작(모드, 응답 수준, on_gate_error, on_undecidable, 승인 도구)은 시작할 때 받은 설정이다.
이 모듈은 도메인을 모른다 (tests/test_layering.py). 항공 조립은 proxy.airline.build_airline_proxy.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Protocol

import anyio
import anyio.lowlevel
import anyio.to_thread
import mcp.types as types
from mcp.server import Server

from proxy.bridge import run_check
from server.config import APPROVAL_TIMEOUT_DEFAULT, check_approval_timeout
from server.store import ApprovalStateError, Store
from tool_call_guard.core import ToolCall
from tool_call_guard.service import GUARD_ERROR_TEXT, CheckOutcome, CheckRequestContext, GuardService, ServiceConfig, Verdict

logger = logging.getLogger(__name__)

# 승인을 기다린 호출을 실행하지 않았을 때 에이전트에게 보내는 문장 (영어). 게이트, 승인자, 메모는 넣지 않는다
REJECTED_TEXT = "This tool call required human approval, and the request was rejected. It was not executed."
EXPIRED_TEXT = "This tool call required human approval, and no decision was made in time. It was not executed."
CHANGED_TEXT = "This tool call was approved, but the situation changed before it could run, so the approval no longer applies. It was not executed."
UNREADABLE_TEXT = "This tool call required human approval, but the decision could not be read. It was not executed."


@dataclass(frozen=True)
class ProxyConfig:
    run_name: str
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    read_timeout: float = 5.0  # 읽기 한 번
    check_timeout: float = 15.0  # 판정 전체
    approval_timeout: float = APPROVAL_TIMEOUT_DEFAULT  # 승인 항목이 만료될 때까지
    approval_poll_interval: float = 0.5  # 기다리는 동안 승인 항목을 읽는 간격

    def __post_init__(self) -> None:
        if not self.run_name:
            raise ValueError("run_name이 필요하다")
        if not 0 < self.read_timeout < self.check_timeout:
            raise ValueError("0 < read_timeout < check_timeout이어야 한다")
        check_approval_timeout(self.approval_timeout)
        interval = self.approval_poll_interval
        if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not 0 < interval < self.approval_timeout:
            raise ValueError(f"approval_poll_interval은 0보다 크고 approval_timeout보다 작아야 한다: {interval!r}")


class Recorder(Protocol):
    """기록하는 곳. 프록시는 이 함수들을 작업 스레드에서만 부른다 (GuardProxy._store)."""

    def record(self, call: ToolCall, context: CheckRequestContext, outcome: CheckOutcome, config: ServiceConfig,
               approval_timeout: float) -> Any:
        """호출 하나를 남기고 seq(events 줄의 번호)와 approval_id를 든 것을 준다. 읽기 호출로는 부르지 않는다."""

    def result(self, seq: int, result: str) -> None:
        """upstream에 보낸 호출의 결과(executed, upstream_error)나 재판정에서 막힘(recheck_blocked)을 적는다."""

    def approval_status(self, approval_id: str) -> str:
        """pending, approved, rejected, expired. 만료는 저장소가 정한다."""

    def expire(self, approval_id: str) -> bool:
        """대기 중이면 지금 만료시킨다. 이미 정해졌으면 그대로 두고 False."""

    def recheck(self, approval_id: str, outcome: CheckOutcome) -> None:
        """승인 뒤 다시 판정한 기록을 승인 항목에 잇는다."""


class StoreRecorder:
    """가드 서버와 같은 SQLite 저장소(server.store.Store)에 같은 함수로 남긴다."""

    def __init__(self, store: Store):
        self.store = store

    def record(self, call: ToolCall, context: CheckRequestContext, outcome: CheckOutcome, config: ServiceConfig,
               approval_timeout: float) -> Any:
        return self.store.record_call(call, context, outcome, config, executor="proxy", approval_timeout=approval_timeout)

    def result(self, seq: int, result: str) -> None:
        self.store.record_result(seq, result)

    def approval_status(self, approval_id: str) -> str:
        return self.store.get_approval(approval_id)["status"]

    def expire(self, approval_id: str) -> bool:
        try:
            self.store.expire_approval(approval_id)
        except ApprovalStateError:
            return False
        return True

    def recheck(self, approval_id: str, outcome: CheckOutcome) -> None:
        self.store.record_recheck(approval_id, outcome.record, outcome.verdict.value)


def same_situation(first: CheckOutcome, again: CheckOutcome) -> bool:
    """다시 판정한 결과에 사람이 승인할 때 보지 못한 것이 없는가. 판정 불가는 (게이트, 이유)의 쌍으로 비교한다."""
    def seen(outcome: CheckOutcome) -> set[Any]:
        return {*outcome.approval_reasons, *((r.gate_id, r.undecidable_reason) for r in outcome.decision.undecidable_results)}

    return seen(again) <= seen(first)


def _error_result(text: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=True)


class GuardProxy:
    def __init__(self, upstream: Any, service: GuardService, config: ProxyConfig, recorder: Recorder):
        self.upstream = upstream
        self.service = service
        self.config = config
        self.recorder = recorder
        self.context = CheckRequestContext(config.run_name, config.session_id)
        self._store_threads = anyio.CapacityLimiter(8)

    def server(self, name: str = "tool-call-guard-proxy") -> Server:
        return Server(name, on_list_tools=self._list_tools, on_call_tool=self._call_tool)

    async def _list_tools(self, ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        result = await self.upstream.list_tools(cursor=params.cursor if params else None)
        return types.ListToolsResult(tools=result.tools, next_cursor=result.next_cursor)

    async def _call_tool(self, ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        request_id = getattr(ctx, "request_id", None)
        call = ToolCall(params.name, dict(params.arguments or {}), None if request_id is None else str(request_id))
        outcome = await self._check(call)
        await anyio.lowlevel.checkpoint_if_cancelled()  # 이미 끊긴 호출은 남기지도 보내지도 않는다
        if not outcome.checked and not outcome.unknown_tool:
            return await self._forward(params, None)  # 읽기 호출. 남길 것이 없으므로 저장소를 기다리지도 않는다
        saved = await self._record(call, outcome)  # 기록이 먼저다. 실패하면 예외가 나가고 upstream에 닿지 않는다

        if outcome.verdict is Verdict.ALLOW:
            return await self._forward(params, saved.seq)
        if outcome.verdict is Verdict.BLOCK:
            return _error_result(outcome.message or "")

        status = await self._wait_for_decision(saved.approval_id)
        if status != "approved":
            return _error_result({"rejected": REJECTED_TEXT, "expired": EXPIRED_TEXT}.get(status, UNREADABLE_TEXT))
        refusal = await self._recheck(call, outcome, saved.approval_id)
        if refusal is not None:
            await self._record_result(saved.seq, "recheck_blocked")
            return _error_result(refusal)
        return await self._forward(params, saved.seq)

    async def _check(self, call: ToolCall) -> CheckOutcome:
        return await run_check(self.service, call, self.context, check_timeout=self.config.check_timeout)

    async def _record(self, call: ToolCall, outcome: CheckOutcome) -> Any:
        return await self._store(self.recorder.record, call, self.context, outcome, self.service.config, self.config.approval_timeout)

    async def _store(self, function: Callable[..., Any], *args: Any) -> Any:
        """저장소를 부르는 유일한 길: 작업 스레드에서, 시작했으면 끝까지.

        다른 프로세스가 쓰고 있으면 몇 초를 기다릴 수 있으므로 이벤트 루프에서 부르지 않는다. 요청이 취소돼도 중간에
        버리지 않는다. 버리면 썼는지 모르게 된다. 스레드 한도를 따로 두어, 버린 판정 스레드가 쌓여도 기록은 된다.
        """
        with anyio.CancelScope(shield=True):
            return await anyio.to_thread.run_sync(function, *args, limiter=self._store_threads)

    async def _forward(self, params: types.CallToolRequestParams, seq: int | None) -> types.CallToolResult:
        await anyio.lowlevel.checkpoint_if_cancelled()  # 기록하는 동안 끊겼으면 보내지 않는다
        # 여기서 예외가 나면 실행됐는지 모른다. 처리 결과를 적지 않는다
        result = await self.upstream.call_tool(params.name, dict(params.arguments or {}))
        if seq is not None:
            await self._record_result(seq, "upstream_error" if result.is_error else "executed")
        return result

    async def _record_result(self, seq: int, result: str) -> None:
        """적지 못해도 에이전트에게는 원래의 답을 준다. 실행된 쓰기를 오류로 답하면 같은 쓰기를 다시 보낼 수 있다."""
        try:
            await self._store(self.recorder.result, seq, result)
        except Exception:
            logger.exception("처리 결과를 기록하지 못했다 (events %s, %s)", seq, result)

    async def _wait_for_decision(self, approval_id: str) -> str | None:
        """정해질 때까지 승인 항목을 되풀이해 읽는다. 만료 시각이 지나도록 읽지 못하면 None.

        만료는 저장소가 정한다. 여기의 시계는 저장소를 읽지 못할 때 언제 그만둘지에만 쓴다.
        기다리다 끊기면 항목을 만료시킨다. 그러지 않으면 운영자가 승인해도 아무 일도 일어나지 않는다.
        """
        give_up = anyio.current_time() + self.config.approval_timeout
        try:
            while True:
                await anyio.sleep(self.config.approval_poll_interval)
                try:
                    status = await self._store(self.recorder.approval_status, approval_id)
                except Exception as e:
                    logger.warning("승인 항목을 읽지 못했다 (%s): %s: %s", approval_id, type(e).__name__, e)
                    if anyio.current_time() >= give_up:
                        return None
                    continue
                if status != "pending":
                    return status
        except BaseException:  # 취소. 이미 정해진 항목이면 그대로 둔다
            try:
                await self._store(self.recorder.expire, approval_id)
            except Exception:
                logger.exception("끊긴 호출의 승인 항목을 만료시키지 못했다 (%s)", approval_id)
            raise

    async def _recheck(self, call: ToolCall, first: CheckOutcome, approval_id: str) -> str | None:
        """승인된 호출을 다시 판정한다. 실행해도 되면 None, 아니면 에이전트에게 보낼 글."""
        again = await self._check(call)
        await anyio.lowlevel.checkpoint_if_cancelled()
        if again.record is None:
            # 판정이 끝까지 돌지 못했다. 승인한 상황인지 확인하지 못했으므로 on_gate_error가 fail_open이어도 막고, 막았다고 남긴다
            await self._record(call, replace(again, verdict=Verdict.BLOCK))
            return GUARD_ERROR_TEXT
        await self._store(self.recorder.recheck, approval_id, again)
        if again.verdict is Verdict.BLOCK:
            return again.message or ""
        return None if same_situation(first, again) else CHANGED_TEXT
