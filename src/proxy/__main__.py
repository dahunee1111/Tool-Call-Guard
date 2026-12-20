"""MCP 프록시 실행 (뼈대). 에이전트 쪽에는 stdio MCP 서버로 보이고, upstream은 stdio로 띄운다.

    PYTHONPATH=src uv run python -m proxy --config proxy.json

모델을 부르지 않는다.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import anyio


async def serve(config_path: Path) -> None:
    from mcp import Client, StdioServerParameters
    from mcp.server.stdio import stdio_server

    from proxy.config import load_settings
    from proxy.airline import build_airline_proxy
    from proxy.proxy import StoreRecorder
    from server.store import Store
    from tool_call_guard.provenance import repo_commit

    settings = load_settings(config_path)
    store = Store(settings.db_path)
    try:
        async with Client(StdioServerParameters(**settings.upstream)) as upstream:
            proxy = build_airline_proxy(
                upstream, settings.service, settings.proxy, StoreRecorder(store), our_commit=repo_commit()
            )
            server = proxy.server()
            async with stdio_server() as (read, write):
                await server.run(read, write, server.create_initialization_options())
    finally:
        store.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Tool Call Guard MCP 프록시")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)
    anyio.run(serve, args.config)


if __name__ == "__main__":
    main()
