"""항공 upstream 전용 어댑터: MCP 읽기 도구의 결과를 ToolBackedAirlineState가 기대하는 값으로 해석한다.

ToolBackedAirlineState의 call_tool 약속: 결과를 돌려주거나, 항목이 없으면 NotFound, 그 밖의 예외는
StateUnavailable(판정 불가)이 된다. 이 모듈은 그 약속에 맞춰 좁게 해석한다.

- NotFound: is_error이고, 본문이 τ²-bench 항공 도구가 내는 문장과 정확히 같을 때만.
    get_user_details        "User {user_id} not found"
    get_reservation_details "Reservation {reservation_id} not found"
    get_flight_status       "Flight {flight_number} not found" 또는 "Flight {flight_number} not found on date {date}"
  τ²-bench 환경이 붙이는 "Error: " 접두어는 있어도 된다. 인자 값도 요청한 값과 같아야 한다.
  ("connection not found"처럼 "not found"만 들어 있는 오류는 NotFound가 아니다.)
- UpstreamResultError (→ StateUnavailable): 그 밖의 is_error, JSON이 아닌 결과, 사전이 아닌 결과,
  게이트가 쓰는 항목이 빠진 결과, 알 수 없는 항공편 상태.

없는 항목을 "판정 불가"가 아니라 "없음"으로 보는 것은 게이트 판정을 바꾸므로(예: 없는 예약), 확실할 때만 그렇게 한다.
"""

from __future__ import annotations

import json
import re
from typing import Any, Mapping

import mcp.types as types

from tool_call_guard.airline.tool_backed import READ_TOOLS_USED, NotFound, reservation_view, user_view

# τ²-bench 항공 FlightDateStatus의 상태 값 (external/tau2-bench/src/tau2/domains/airline/data_model.py)
FLIGHT_STATUSES = frozenset({"available", "on time", "flying", "landed", "cancelled", "delayed"})

_PREFIX = r"(?:Error: )?"


class UpstreamResultError(Exception):
    """upstream 결과를 해석할 수 없다. ToolBackedAirlineState가 StateUnavailable로 바꾼다."""


def _not_found_patterns(name: str, args: Mapping[str, Any]) -> list[re.Pattern[str]]:
    q = lambda key: re.escape(str(args.get(key, "")))  # noqa: E731
    if name == "get_user_details":
        texts = [rf"User {q('user_id')} not found"]
    elif name == "get_reservation_details":
        texts = [rf"Reservation {q('reservation_id')} not found"]
    elif name == "get_flight_status":
        texts = [rf"Flight {q('flight_number')} not found", rf"Flight {q('flight_number')} not found on date {q('date')}"]
    else:
        texts = []
    return [re.compile(_PREFIX + t) for t in texts]


def _text(result: types.CallToolResult) -> str:
    return "".join(c.text for c in result.content if isinstance(c, types.TextContent)).strip()


def interpret(name: str, args: Mapping[str, Any], result: types.CallToolResult) -> Any:
    if name not in READ_TOOLS_USED:
        raise UpstreamResultError(f"읽기 도구가 아니다: {name}")
    text = _text(result)
    if result.is_error:
        if any(p.fullmatch(text) for p in _not_found_patterns(name, args)):
            raise NotFound(text)
        raise UpstreamResultError(f"upstream error from {name}: {text[:200]}")

    if name == "get_flight_status":
        status = _flight_status(result, text)
        if status not in FLIGHT_STATUSES:
            raise UpstreamResultError(f"알 수 없는 항공편 상태: {status!r}")
        return status

    data = result.structured_content
    if not isinstance(data, dict):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise UpstreamResultError(f"{name} 결과가 JSON이 아니다: {text[:200]!r}") from None
    if not isinstance(data, dict):
        raise UpstreamResultError(f"{name} 결과가 객체가 아니다: {type(data).__name__}")
    try:
        (user_view if name == "get_user_details" else reservation_view)(data)  # 게이트가 쓰는 항목이 다 있는지
    except Exception as e:
        raise UpstreamResultError(f"{name} 결과에 필요한 항목이 없거나 형식이 다르다: {type(e).__name__}: {e}") from None
    return data


def _flight_status(result: types.CallToolResult, text: str) -> Any:
    sc = result.structured_content
    if isinstance(sc, dict) and set(sc) == {"result"}:
        return sc["result"]
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return text  # 상태 문자열을 그대로 준 경우 ("landed")
    return value


class AirlineUpstreamReader:
    """upstream Client로 읽기 도구를 부르고 interpret()으로 해석한다 (비동기). bridge.sync_caller에 넘긴다."""

    def __init__(self, client: Any):
        self._client = client

    async def __call__(self, name: str, arguments: Mapping[str, Any]) -> Any:
        result = await self._client.call_tool(name, dict(arguments))
        return interpret(name, arguments, result)
