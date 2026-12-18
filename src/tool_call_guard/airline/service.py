"""항공 도메인용 판정 서비스 조립과, 뼈대에서 쓰는 가짜 상태 소스.

가드 서버와 MCP 프록시는 상태를 같은 방식으로 읽는다: 읽기 도구를 부르는 함수(call_tool)를 주입받아
ToolBackedAirlineState에 넘긴다 (측정 루프와 같은 구현체). 무엇이 call_tool이 되는지만 다르다.
- 뼈대와 테스트: SnapshotToolCaller (τ²-bench 항공 db.json 형식의 사전을 읽는다. 쓰지 않는다)
- 25-27일차: MCP 읽기 도구를 부르는 함수
"""

from __future__ import annotations

import copy
from typing import Any, Iterable, Mapping

from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.state import AIRLINE_READ_TOOLS, AIRLINE_WRITE_TOOLS, RecordingStateReader
from tool_call_guard.airline.tool_backed import NotFound, ToolBackedAirlineState, ToolCaller
from tool_call_guard.core import GateRegistry, StateFailurePolicy
from tool_call_guard.service import GuardService, ServiceConfig


def build_airline_service(
    call_tool: ToolCaller,
    config: ServiceConfig,
    *,
    gates: Iterable[Any] | None = None,
    our_commit: str | None = None,
) -> GuardService:
    """서버·프록시용 판정 서비스. 등록기는 판정 불가 정책(UNDECIDABLE)이고, 게이트는 기본으로 측정과 같은 ALL_GATES다."""
    registry = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    for gate in ALL_GATES if gates is None else gates:
        registry.register(gate)

    def record_reads(state):
        recorder = RecordingStateReader(state)
        return recorder, lambda: list(recorder.reads)

    return GuardService(
        registry,
        lambda: ToolBackedAirlineState(call_tool),
        config,
        read_tools=AIRLINE_READ_TOOLS,
        our_commit=our_commit,
        record_reads=record_reads,
    )


class SnapshotToolCaller:
    """τ²-bench 항공 db.json 형식의 사전에서 읽기 도구 세 개를 흉내 낸다 (뼈대·테스트용 가짜 상태 소스).

    읽기만 한다. 결과는 복사해서 돌려주므로 호출한 쪽이 바꿔도 원본이 그대로다.
    """

    def __init__(self, db: Mapping[str, Any]):
        self._db = db

    def __call__(self, name: str, arguments: Mapping[str, Any]) -> Any:
        if name == "get_user_details":
            return self._get("users", arguments["user_id"])
        if name == "get_reservation_details":
            return self._get("reservations", arguments["reservation_id"])
        if name == "get_flight_status":
            flight = self._get("flights", arguments["flight_number"])
            dates = flight.get("dates", {})
            if arguments["date"] not in dates:
                raise NotFound(f"flight {arguments['flight_number']} on {arguments['date']}")
            return dates[arguments["date"]]["status"]
        raise ValueError(f"지원하지 않는 읽기 도구: {name}")

    def _get(self, table: str, key: str) -> Any:
        try:
            return copy.deepcopy(self._db[table][key])
        except KeyError:
            raise NotFound(f"{table}/{key}") from None
