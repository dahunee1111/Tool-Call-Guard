"""시연용 항공 도구 서버: τ²-bench 항공 환경을 stdio MCP 서버로 감싼다. 인자도 설정 파일도 없다.

    PYTHONPATH=src uv run python -m airline_demo.upstream

- 도구 목록과 답은 τ²-bench가 만든 것을 그대로 낸다. 오류 문장도 고치지 않는다: 프록시가
  "Error: Reservation … not found"를 "없음"으로 읽는다 (proxy.airline_upstream).
- 상태는 메모리에만 있다. 뜰 때 DB 파일을 한 번 읽고, 파일에 쓰지 않는다. 다시 띄우면 처음 상태다.
- 모델을 부르지 않고 키가 필요 없다. 그런데 tau2를 import하면 .env를 환경에 올리고, 함께 올라오는 litellm이
  모델 가격표를 받으러 밖으로 연결한다. 그래서 tau2는 prepare_process() 뒤에만 import한다.
  이 모듈을 import하는 것만으로는 tau2도 올라오지 않고 환경도 바뀌지 않는다.
"""

from __future__ import annotations

import os
from typing import Any

import anyio
import mcp.types as types
from loguru import logger
from mcp.server import Server
from mcp.server.stdio import stdio_server

SWITCHES = {
    "PYTHON_DOTENV_DISABLED": "1",  # tau2와 litellm이 부르는 load_dotenv()가 아무것도 읽지 않는다
    "LITELLM_LOCAL_MODEL_COST_MAP": "True",  # litellm이 설치된 가격표를 쓰고 밖으로 연결하지 않는다
}


def prepare_process() -> None:
    """tau2를 import하기 전에 이 프로세스에 한 번 한다. 이미 있는 값도 덮어쓴다."""
    os.environ.update(SWITCHES)
    logger.disable("tau2")  # 도구가 답할 때마다 예약 내용 전체를 표준 오류에 적는다


class AirlineTools:
    """τ²-bench 항공 환경 하나와 그것을 보여 주는 MCP 서버. 만들 때마다 새 DB다."""

    def __init__(self) -> None:
        from tau2.domains.airline.environment import get_environment

        self._environment = get_environment()

    def server(self) -> Server:
        return Server("airline-demo", on_list_tools=self._list, on_call_tool=self._call)

    async def _list(self, ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        functions = [tool.openai_schema["function"] for tool in self._environment.get_tools()]
        return types.ListToolsResult(tools=[
            types.Tool(name=f["name"], description=f["description"], input_schema=f["parameters"]) for f in functions
        ])

    async def _call(self, ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        from tau2.data_model.message import ToolCall

        # 중간에 await가 없다. 그래서 도구가 도는 동안 다른 호출이 끼어들지 않는다
        answer = self._environment.get_response(ToolCall(name=params.name, arguments=dict(params.arguments or {})))
        return types.CallToolResult(content=[types.TextContent(type="text", text=answer.content or "")], is_error=answer.error)


async def serve(tools: AirlineTools) -> None:
    server = tools.server()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    """시작하지 못하면 이유 한 줄을 표준 오류에 쓰고 코드 1로 끝낸다. 표준 입력이 닫히면 코드 0으로 끝난다."""
    prepare_process()
    try:
        tools = AirlineTools()
    except Exception as e:  # 여기서 하는 일은 tau2를 import하고 데이터를 읽는 것뿐이다
        raise SystemExit("항공 도구 서버를 시작하지 못했다: " + " ".join(f"{type(e).__name__}: {e}".split())) from None
    anyio.run(serve, tools)


if __name__ == "__main__":
    main()
