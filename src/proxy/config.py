"""MCP 프록시 설정. JSON 파일 하나로 시작할 때 받는다 (에이전트가 고르지 않는다).

예:
{
  "run_name": "demo",
  "db_path": "proxy.sqlite3",
  "upstream": {"command": "python", "args": ["-m", "my_airline_mcp_server"]},
  "read_timeout": 5, "check_timeout": 15,
  "mode": "enforce", "feedback_level": "with_hint",
  "on_gate_error": "fail_closed", "on_undecidable": "allow", "approval_tools": []
}
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from proxy.proxy import ProxyConfig
from tool_call_guard.service import ServiceConfig

SERVICE_KEYS = ("mode", "feedback_level", "on_gate_error", "on_undecidable", "approval_tools")
PROXY_KEYS = ("run_name", "session_id", "read_timeout", "check_timeout")
UPSTREAM_KEYS = ("command", "args", "env", "cwd")


class ProxyConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ProxySettings:
    service: ServiceConfig
    proxy: ProxyConfig
    upstream: dict[str, Any]
    db_path: str


def load_settings(path: Path) -> ProxySettings:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = sorted(set(data) - {*SERVICE_KEYS, *PROXY_KEYS, "upstream", "db_path"})
    if unknown:
        raise ProxyConfigError(f"모르는 설정 항목: {unknown}")
    upstream = data.get("upstream")
    if not isinstance(upstream, dict) or "command" not in upstream:
        raise ProxyConfigError("upstream.command가 필요하다")
    bad = sorted(set(upstream) - set(UPSTREAM_KEYS))
    if bad:
        raise ProxyConfigError(f"모르는 upstream 항목: {bad}")
    try:
        return ProxySettings(
            service=ServiceConfig(**{k: data[k] for k in SERVICE_KEYS if k in data}),
            proxy=ProxyConfig(**{k: data[k] for k in PROXY_KEYS if k in data}),
            upstream=upstream,
            db_path=data.get("db_path", "proxy.sqlite3"),
        )
    except (TypeError, ValueError) as e:
        raise ProxyConfigError(str(e)) from e
