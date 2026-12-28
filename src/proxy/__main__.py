"""MCP 프록시 실행. 에이전트 쪽에는 stdio MCP 서버로 보이고, upstream은 stdio로 띄운다.

    PYTHONPATH=src uv run python -m proxy --config proxy.json

모델을 부르지 않는다.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import anyio


class UpstreamStartError(RuntimeError):
    pass


async def serve(config_path: Path) -> None:
    from mcp import Client, StdioServerParameters
    from mcp.server.stdio import stdio_server

    from proxy.config import load_settings
    from proxy.airline import build_airline_proxy
    from proxy.proxy import StoreRecorder
    from server.store import Store
    from tool_call_guard.provenance import repo_commit
    from tool_call_guard.service import ServiceConfigError

    settings = load_settings(config_path)
    client = Client(StdioServerParameters(**settings.upstream))
    store = Store(settings.db_path)
    connected = False
    try:
        # upstream을 띄우기 전에 조립한다. 설정이 틀리면 여기서 끝난다
        proxy = build_airline_proxy(client, settings.service, settings.proxy, StoreRecorder(store), our_commit=repo_commit())
        # 제한 시간은 연결될 때까지만 건다. 넘기면 SDK가 upstream 프로세스를 끝낸 뒤 여기로 돌아온다
        with anyio.move_on_after(settings.upstream_start_timeout) as starting:
            async with client:
                if not starting.cancel_called:
                    starting.deadline = math.inf
                    connected = True
                    server = proxy.server()
                    async with stdio_server() as (read, write):
                        await server.run(read, write, server.create_initialization_options())
        if not connected:
            command = " ".join([settings.upstream["command"], *settings.upstream.get("args", [])])
            raise UpstreamStartError(f"upstream이 {settings.upstream_start_timeout:g}초 안에 답하지 않았다 ({command})")
    except Exception as e:
        if connected or isinstance(e, (ServiceConfigError, UpstreamStartError)):
            raise
        raise UpstreamStartError(f"upstream을 띄우지 못했다 ({settings.upstream['command']}): {_first(e)}") from e
    finally:
        store.close()


def _first(e: BaseException) -> str:
    """작업 그룹이 묶어서 낸 예외에서 첫 이유를 꺼낸다."""
    while isinstance(e, BaseExceptionGroup):
        e = e.exceptions[0]
    return f"{type(e).__name__}: {e}"


def main(argv: list[str] | None = None) -> None:
    """시작하지 못하면 이유 한 줄을 표준 오류에 쓰고 코드 1로 끝낸다 (표준 출력은 MCP가 쓴다). 버그는 traceback을 남긴다."""
    from proxy.config import ProxyConfigError
    from server.store import StoreFileError
    from tool_call_guard.service import ServiceConfigError

    parser = argparse.ArgumentParser(description="Tool Call Guard MCP 프록시")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        anyio.run(serve, args.config)
    except (ProxyConfigError, ServiceConfigError, StoreFileError, UpstreamStartError) as e:
        raise SystemExit("프록시를 시작하지 못했다: " + " ".join(str(e).split())) from None


if __name__ == "__main__":
    main()
