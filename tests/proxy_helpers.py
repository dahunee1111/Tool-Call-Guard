"""MCP 프록시 테스트용 가짜 upstream: τ²-bench 항공 db.json 스냅숏을 읽는 MCP 서버.

응답 형식은 τ²-bench 환경을 따른다: 성공은 결과의 JSON 문자열, 실패는 is_error와 "Error: {예외 문장}".
받은 호출은 모두 calls에 남는다 (막힌 쓰기가 도달하지 않았는지 확인용).
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import anyio
import mcp.types as types
from mcp import Client
from mcp.server import Server

from proxy.airline import build_airline_proxy
from proxy.proxy import ProxyConfig
from tests.service_helpers import Exploding, NoBasicEconomyCancel, load_db
from tool_call_guard.core import GateResult
from tool_call_guard.service import ServiceConfig

WRITE_TOOLS = ("cancel_reservation", "update_reservation_baggages", "update_reservation_passengers")
# 항공 도구 목록에 없는 도구 (upstream에 새로 생긴 쓰기 도구 흉내)
UNKNOWN_TOOLS = ("delete_user_account",)
READ_TOOLS = ("get_user_details", "get_reservation_details", "get_flight_status")


def _text(text: str, *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=error)


class FakeAirlineUpstream:
    def __init__(self, db: dict[str, Any], *, hang_reads: bool = False, read_errors: dict[str, str] | None = None,
                 write_error: str | None = None, log: str | None = None):
        self.db = db
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.hang_reads = hang_reads
        self.log = log  # 받은 호출의 이름을 적을 파일 (다른 프로세스로 띄울 때)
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
        if self.log is not None:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(params.name + "\n")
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


class BrokenPipe:
    """쓰기를 보내다가 연결이 끊긴 upstream 흉내: 실행됐는지 알 수 없다."""

    def __init__(self, client):
        self.client = client

    async def call_tool(self, name, arguments):
        if name == "cancel_reservation":
            raise ConnectionError("lost")
        return await self.client.call_tool(name, arguments)


class OffLoop:
    """기록하는 곳을 감싼다. 이벤트 루프 스레드에서 불리면 failures에 남긴다 (예외는 프록시가 삼킬 수 있다)."""

    def __init__(self, recorder):
        self.recorder = recorder
        self.failures: list[str] = []

    def __getattr__(self, name):
        function = getattr(self.recorder, name)

        def checked(*args):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return function(*args)
            self.failures.append(name)
            raise AssertionError(f"이벤트 루프에서 {name}을 불렀다")

        return checked


LIMIT = 10  # 어떤 테스트도 이 시간 안에 끝나야 한다 (멈춤 방지)


def run_proxy(scenario, *, upstream=None, gates=None, recorder=None, wrap=lambda client: client, on_proxy=lambda proxy: None,
              read_timeout=0.5, check_timeout=3.0, approval_timeout=50, approval_poll_interval=0.05, **service_cfg):
    """프록시를 띄우고 scenario(client)를 돌린다. (결과, upstream, recorder)를 돌려준다."""
    up = upstream or FakeAirlineUpstream(load_db())
    rec = recorder or MemoryRecorder()
    off_loop = OffLoop(rec)
    gates = (NoBasicEconomyCancel(), Exploding()) if gates is None else gates

    async def main():
        with anyio.fail_after(LIMIT):
            async with Client(up.server()) as up_client:
                proxy = build_airline_proxy(
                    wrap(up_client), ServiceConfig(**service_cfg),
                    ProxyConfig("proxy_test", "sess-1", read_timeout=read_timeout, check_timeout=check_timeout,
                                approval_timeout=approval_timeout, approval_poll_interval=approval_poll_interval),
                    off_loop, gates=gates,
                )
                on_proxy(proxy)
                async with Client(proxy.server()) as client:
                    return await scenario(client)

    result = anyio.run(main)
    assert off_loop.failures == []
    return result, up, rec


def call(name, **args):
    async def scenario(client):
        return await client.call_tool(name, args)
    return scenario


def text(result):
    return result.content[0].text


class MemoryRecorder:
    def __init__(self):
        self.decisions: list[tuple[Any, str]] = []
        self.errors: list[dict[str, Any]] = []
        self.unknown: list[dict[str, Any]] = []
        self.results: list[tuple[int, str]] = []
        self._seq = 0

    def record(self, call, context, outcome, config, approval_timeout):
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
        return SimpleNamespace(seq=self._seq, approval_id=None)  # 승인 대기는 실제 저장소로 시험한다

    def result(self, seq, result):
        self.results.append((seq, result))
