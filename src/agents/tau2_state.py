"""τ²-bench 에이전트가 받은 도구로 게이트용 상태 읽기를 만든다.

에이전트가 받은 도구는 실행기와 같은 DB를 본다 (2026-12-18 확인: 쓰기 뒤 읽기가 새 값을 보고,
읽어도 DB 해시가 그대로다. tests/test_tau2_state.py가 계속 확인한다).
도구를 메시지 없이 직접 부르므로 대화 기록과 τ²-bench 단계 수에 들어가지 않는다.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from tool_call_guard.airline.tool_backed import READ_TOOLS_USED, NotFound, ToolBackedAirlineState


def tau2_tool_caller(tools: Iterable[Any]):
    """τ²-bench Tool 목록에서 읽기 도구만 골라 call_tool 함수를 만든다.

    항공 읽기 도구는 없는 항목에 `ValueError("... not found ...")`를 던진다. 이것만 NotFound로 바꾼다.
    """
    by_name = {t.name: t for t in tools}
    missing = sorted(READ_TOOLS_USED - by_name.keys())
    if missing:
        raise ValueError(f"에이전트 도구에 필요한 읽기 도구가 없다: {missing}")
    read_tools = {name: by_name[name] for name in READ_TOOLS_USED}

    def call_tool(name: str, arguments: Mapping[str, Any]) -> Any:
        try:
            return read_tools[name](**arguments)
        except ValueError as e:
            if "not found" in str(e):
                raise NotFound(str(e)) from e
            raise

    return call_tool


def tau2_airline_state(tools: Iterable[Any]) -> ToolBackedAirlineState:
    return ToolBackedAirlineState(tau2_tool_caller(tools))
