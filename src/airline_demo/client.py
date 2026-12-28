"""시연 클라이언트: 프록시를 자식 프로세스로 띄우고 정해진 다섯 호출을 보낸다. 모델을 부르지 않는다.

에이전트 자리에 서는 MCP 클라이언트다. 승인이나 거절은 하지 않는다. 같은 DB 파일을 쓰는 가드 서버에서 운영자가 한다.
프록시가 upstream(airline_demo.upstream)을 다시 자식 프로세스로 띄운다. 이 모듈은 프록시와 서버의 코드를 import하지 않는다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import anyio
from mcp import Client, MCPError, StdioServerParameters
from mcp.client.stdio import stdio_client

from airline_demo.calls import CALLS, CANCEL_FLOWN, CANCEL_INSURED, CHANGE_BASIC_ECONOMY, DELETE_USER, RESERVATIONS, UPGRADE, DemoCall

SRC = Path(__file__).resolve().parents[1]
APPROVAL_TIMEOUT_DEFAULT = 300.0
STAGGER_DEFAULT = 0.5
# 호출의 제한 시간은 승인을 기다리는 시간보다 이만큼 길다. 먼저 끊으면 만료의 답을 받지 못한다
CALL_MARGIN = 30.0
START_FAILED = "시작하지 못했다"  # 프록시와 upstream이 시작하지 못할 때 쓰는 한 줄에 들어 있는 말


class DemoError(RuntimeError):
    """시연을 시작하지 못했거나 끝까지 하지 못했다. 글은 한 줄이다."""


@dataclass(frozen=True)
class ToolsListed:
    names: tuple[str, ...]


@dataclass(frozen=True)
class CallAnswered:
    call: DemoCall
    is_error: bool
    text: str


@dataclass(frozen=True)
class WaitingForOperator:
    calls: tuple[DemoCall, ...]
    seconds: float


@dataclass(frozen=True)
class ReservationRead:
    reservation_id: str
    cabin: str
    status: str | None  # 취소되면 "cancelled", 아니면 None


Step = ToolsListed | CallAnswered | WaitingForOperator | ReservationRead


@dataclass(frozen=True)
class DemoResult:
    session_id: str
    tools: tuple[str, ...]
    answers: dict[int, CallAnswered]  # 호출 번호 → 답
    reservations: dict[str, ReservationRead]
    proxy_log: str  # 프록시와 upstream이 표준 오류에 쓴 것. 보통은 비어 있다


def child_env() -> dict[str, str]:
    """자식에게 더 넘기는 환경. SDK가 여기에 PATH 같은 기본값만 더한다. 부모의 환경(모델 키, 가드 서버의 키)은 가지 않는다."""
    return {"PYTHONPATH": str(SRC), "PYTHONUTF8": "1"}


def proxy_config(db: Path, session_id: str, approval_timeout: float) -> dict[str, Any]:
    return {
        "run_name": "demo",
        "session_id": session_id,
        "db_path": str(db),
        "approval_timeout": approval_timeout,
        "on_undecidable": "needs_approval",  # 게이트가 정하지 못한 호출(3번, 4번)을 사람에게 묻는다
        "upstream": {"command": sys.executable, "args": ["-m", "airline_demo.upstream"], "env": child_env(), "cwd": str(SRC)},
    }


def proxy_command(config: Path) -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=["-m", "proxy", "--config", str(config)], env=child_env(), cwd=str(SRC))


async def run_demo(
    db: Path,
    *,
    approval_timeout: float = APPROVAL_TIMEOUT_DEFAULT,
    stagger: float = STAGGER_DEFAULT,
    on_step: Callable[[Step], None] = lambda step: None,
) -> DemoResult:
    """시연을 처음부터 끝까지 한다. 단계가 끝날 때마다 on_step을 부른다. 운영자가 무엇을 고르든 끝까지 가면 결과를 돌려준다."""
    session_id = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="airline-demo-", ignore_cleanup_errors=True) as folder:
        config, log = Path(folder) / "proxy.json", Path(folder) / "proxy.log"
        config.write_text(json.dumps(proxy_config(Path(db).absolute(), session_id, approval_timeout)), encoding="utf-8")
        connected = False
        try:
            with log.open("w", encoding="utf-8") as errlog:
                async with Client(stdio_client(proxy_command(config), errlog=errlog)) as client:
                    connected = True
                    tools, answers, reservations = await _Demo(client, approval_timeout, stagger, on_step).run()
        except Exception as e:
            first = _first(e)
            if connected and not isinstance(first, (DemoError, MCPError, TimeoutError)):
                raise  # 이 클라이언트의 버그다. 가리지 않는다
            reason = _reason(first, log)
            if START_FAILED not in reason:
                reason = ("시연을 끝까지 하지 못했다: " if connected else "프록시를 띄우지 못했다: ") + reason
            raise DemoError(reason) from e
        return DemoResult(session_id, tools, answers, reservations, log.read_text(encoding="utf-8", errors="replace"))


class _Demo:
    def __init__(self, client: Client, approval_timeout: float, stagger: float, on_step: Callable[[Step], None]):
        self.client, self.approval_timeout, self.stagger, self.on_step = client, approval_timeout, stagger, on_step
        self.answers: dict[int, CallAnswered] = {}

    async def run(self) -> tuple[tuple[str, ...], dict[int, CallAnswered], dict[str, ReservationRead]]:
        tools = tuple(tool.name for tool in (await self.client.list_tools()).tools)
        self.on_step(ToolsListed(tools))
        await self._send(UPGRADE)
        await self._send(CANCEL_FLOWN)
        async with anyio.create_task_group() as waiting:
            # 3번과 4번은 함께 승인을 기다리고, 그동안 5번이 끝난다. 간격은 기록이 번호 순서로 남게 하려는 것이다
            waiting.start_soon(self._send, CANCEL_INSURED)
            await anyio.sleep(self.stagger)
            waiting.start_soon(self._send, CHANGE_BASIC_ECONOMY)
            await anyio.sleep(self.stagger)
            await self._send(DELETE_USER)
            if left := tuple(call for call in CALLS if call.number not in self.answers):
                self.on_step(WaitingForOperator(left, self.approval_timeout))
        return tools, dict(sorted(self.answers.items())), {rid: await self._read(rid) for rid in RESERVATIONS}

    async def _send(self, call: DemoCall) -> None:
        result = await self.client.call_tool(call.tool, call.arguments, read_timeout_seconds=self.approval_timeout + CALL_MARGIN)
        self.answers[call.number] = answer = CallAnswered(call, bool(result.is_error), _text(result))
        self.on_step(answer)

    async def _read(self, reservation_id: str) -> ReservationRead:
        result = await self.client.call_tool("get_reservation_details", {"reservation_id": reservation_id}, read_timeout_seconds=CALL_MARGIN)
        if result.is_error:
            raise DemoError(f"예약 {reservation_id}를 읽지 못했다: {_text(result)}")
        reservation = json.loads(_text(result))
        read = ReservationRead(reservation_id, reservation["cabin"], reservation["status"])
        self.on_step(read)
        return read


def _text(result: Any) -> str:
    return "".join(getattr(content, "text", "") for content in result.content)


def _first(e: BaseException) -> BaseException:
    """작업 그룹이 묶어서 낸 예외에서 첫 이유를 꺼낸다."""
    while isinstance(e, BaseExceptionGroup):
        e = e.exceptions[0]
    return e


def _reason(e: BaseException, log: Path) -> str:
    """한 줄. 연결이 끊긴 것보다 프록시와 upstream이 표준 오류에 남긴 이유가 낫다."""
    if isinstance(e, DemoError):
        return " ".join(str(e).split())
    lines = [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    said = [line for line in lines if START_FAILED in line] or lines[-1:] or [f"{type(e).__name__}: {e}"]
    return " / ".join(" ".join(line.split()) for line in said)
