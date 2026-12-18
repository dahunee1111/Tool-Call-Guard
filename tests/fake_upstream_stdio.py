"""가짜 항공 upstream을 stdio MCP 서버로 띄운다 (프록시 실행 테스트용).

    python -m tests.fake_upstream_stdio
"""

import anyio
from mcp.server.stdio import stdio_server

from tests.proxy_helpers import FakeAirlineUpstream
from tests.service_helpers import load_db


async def main() -> None:
    server = FakeAirlineUpstream(load_db()).server()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
