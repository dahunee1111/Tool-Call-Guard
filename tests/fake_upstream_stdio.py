"""가짜 항공 upstream을 stdio MCP 서버로 띄운다 (프록시 실행 테스트용).

    python -m tests.fake_upstream_stdio

환경 변수 FAKE_UPSTREAM_LOG가 있으면 받은 호출의 이름을 그 파일에 적는다.
"""

import os

import anyio
from mcp.server.stdio import stdio_server

from tests.proxy_helpers import FakeAirlineUpstream
from tests.service_helpers import load_db


async def main() -> None:
    server = FakeAirlineUpstream(load_db(), log=os.environ.get("FAKE_UPSTREAM_LOG")).server()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
