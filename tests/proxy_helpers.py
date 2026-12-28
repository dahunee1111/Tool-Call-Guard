"""MCP 프록시 테스트용 가짜 upstream: τ²-bench 항공 db.json 스냅숏을 읽는 MCP 서버.

응답 형식은 τ²-bench 환경을 따른다: 성공은 결과의 JSON 문자열, 실패는 is_error와 "Error: {예외 문장}".
받은 호출은 모두 calls에 남는다 (막힌 쓰기가 도달하지 않았는지 확인용).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import anyio
import mcp.types as types
from mcp.server import Server

from tool_call_guard.core import GateResult

WRITE_TOOLS = ("cancel_reservation", "update_reservation_baggages", "update_reservation_passengers")
# 항공 도구 목록에 없는 도구 (upstream에 새로 생긴 쓰기 도구 흉내)
UNKNOWN_TOOLS = ("delete_user_account",)
READ_TOOLS = ("get_user_details", "get_reservation_details", "get_flight_status")


def _text(text: str, *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=error)


class FakeAirlineUpstream:
    def __init__(self, db: dict[str, Any], *, hang_reads: bool = False, read_errors: dict[str, str] | None = None,
                 write_error: str | None = None):
        self.db = db
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.hang_reads = hang_reads
        self.write_error = write_error  # 쓰기 도구가 돌려줄 is_error 본문
        self.read_errors = read_errors or {}  # 읽기 도구 이름 → 돌려줄 is_error 본문

    def writes(self) -> list[str]:
        return [name for name, _ in self.calls if name in WRITE_TOOLS or name in UNKNOWN_TOOLS]

    def server(self) -> Server:
        return Server("fake-airline", on_list_tools=self._list, on_call_tool=self._call)

    async def _list(self, ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=n, description=n, input_schema={"type": "object"}) for n in (*READ_TOOLS, *WRITE_TOOLS, *UNKNOWN_TOOLS)
        ])

    async def _call(self, ctx, params) -> types.CallToolResult:
        args = dict(params.arguments or {})
        self.calls.append((params.name, args))
        if params.name in WRITE_TOOLS or params.name in UNKNOWN_TOOLS:
            return _text(self.write_error, error=True) if self.write_error else _text(json.dumps({"ok": params.name}))
        if self.hang_reads:
            await anyio.sleep_forever()
        if params.name in self.read_errors:
            return _text(self.read_errors[params.name], error=True)
        try:
            return _text(self._read(params.name, args))
        except ValueError as e:
            return _text(f"Error: {e}", error=True)

    def _read(self, name: str, args: dict[str, Any]) -> str:
        if name == "get_user_details":
            if args["user_id"] not in self.db["users"]:
                raise ValueError(f"User {args['user_id']} not found")
            return json.dumps(self.db["users"][args["user_id"]])
        if name == "get_reservation_details":
            if args["reservation_id"] not in self.db["reservations"]:
                raise ValueError(f"Reservation {args['reservation_id']} not found")
            return json.dumps(self.db["reservations"][args["reservation_id"]])
        flight = self.db["flights"].get(args["flight_number"])
        if flight is None:
            raise ValueError(f"Flight {args['flight_number']} not found")
        if args["date"] not in flight["dates"]:
            raise ValueError(f"Flight {args['flight_number']} not found on date {args['date']}")
        return flight["dates"][args["date"]]["status"]


class SleepGate:
    """테스트 전용: 읽기 없이 오래 걸리는 게이트. 끝나면 finished가 켜진다."""

    gate_id = "test_sleep"
    version = 1
    tool_names = frozenset({"update_reservation_passengers"})
    rule_refs = ("test",)

    def __init__(self, seconds: float):
        self.seconds = seconds
        self.finished = threading.Event()

    def check(self, call, state):
        time.sleep(self.seconds)
        self.finished.set()
        return GateResult.block(self.gate_id, self.rule_refs, reason="late block (test)", hint="none")


class MemoryRecorder:
    def __init__(self):
        self.decisions: list[tuple[Any, str]] = []
        self.errors: list[dict[str, Any]] = []
        self.unknown: list[dict[str, Any]] = []
        self.results: list[tuple[int, str]] = []
        self._seq = 0

    def record(self, call, context, outcome, config):
        entry = {"tool_name": call.name, "verdict": outcome.verdict.value}
        if outcome.record is not None:
            self.decisions.append((outcome.record, outcome.verdict.value))
        elif outcome.guard_error is not None:
            self.errors.append({**entry, "error": outcome.guard_error})
        elif outcome.unknown_tool:
            self.unknown.append(entry)
        else:
            return None
        self._seq += 1
        return self._seq

    def result(self, seq, result):
        self.results.append((seq, result))
