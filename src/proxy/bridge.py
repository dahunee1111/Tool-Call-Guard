"""동기 게이트와 비동기 MCP를 잇는 다리 (범용, 도메인을 모른다).

게이트와 ToolBackedAirlineState는 동기 함수이고, 측정과 같은 코드를 쓰기 위해 동기로 둔다. 프록시의
on_call_tool과 upstream Client는 비동기다. 이벤트 루프 스레드에서 동기 게이트를 돌리면, 게이트가 읽기를
기다리는 동안 루프가 멈춰 upstream 응답을 처리할 수 없다 (교착).

그래서:
1. 판정 전체(GuardService.check)를 작업 스레드에서 돌린다: run_check().
2. 게이트가 상태를 읽을 때만 이벤트 루프로 되돌아가 비동기 읽기를 하고, 작업 스레드는 결과를 기다린다:
   sync_caller(). 이벤트 루프는 계속 돌므로 upstream 응답이 처리된다.

제한 시간은 두 겹이다.
- 읽기마다 (read_timeout): 넘기면 TimeoutError → ToolBackedAirlineState가 StateUnavailable로 바꾼다 → 판정 불가.
- 판정 전체 (check_timeout): 넘기면 판정 서비스의 오류 응답(on_gate_error, 기본 막음). 작업 스레드는 취소할 수
  없으므로 abandon_on_cancel로 버린다. 버린 스레드가 나중에 끝내도 그 결과는 아무 데도 가지 않는다
  (기록은 이벤트 루프 쪽에서 run_check의 반환값으로만 쓴다).
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Mapping

import anyio

from tool_call_guard.core import ToolCall
from tool_call_guard.service import CheckOutcome, CheckRequestContext, GuardService

AsyncReader = Callable[[str, Mapping[str, Any]], Awaitable[Any]]
SyncCaller = Callable[[str, Mapping[str, Any]], Any]


def sync_caller(read: AsyncReader, *, read_timeout: float) -> SyncCaller:
    """비동기 읽기를 작업 스레드에서 부를 수 있는 동기 함수로 바꾼다.

    작업 스레드(anyio.to_thread)에서만 부를 수 있다. 이벤트 루프 스레드에서 부르면 멈추지 않고
    anyio.NoEventLoopError(RuntimeError)가 난다.
    """
    if read_timeout <= 0:
        raise ValueError("read_timeout은 0보다 커야 한다")

    async def timed(name: str, arguments: dict[str, Any]) -> Any:
        with anyio.fail_after(read_timeout):
            return await read(name, arguments)

    def call(name: str, arguments: Mapping[str, Any]) -> Any:
        return anyio.from_thread.run(timed, name, dict(arguments))

    return call


async def run_check(service: GuardService, call: ToolCall, context: CheckRequestContext, *, check_timeout: float) -> CheckOutcome:
    """판정을 작업 스레드에서 돌린다. 제한 시간을 넘기면 스레드를 버리고 오류 응답을 돌려준다."""
    with anyio.move_on_after(check_timeout):
        return await anyio.to_thread.run_sync(service.check, call, context, abandon_on_cancel=True)
    return service.error_outcome(f"CheckTimeout: policy check did not finish within {check_timeout}s")
