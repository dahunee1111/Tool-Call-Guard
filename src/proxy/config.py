"""MCP 프록시 설정. JSON 파일 하나로 시작할 때 받는다 (에이전트가 고르지 않는다).

예:
{
  "run_name": "demo",
  "db_path": "proxy.sqlite3",
  "upstream": {"command": "python", "args": ["-m", "my_airline_mcp_server"]},
  "upstream_start_timeout": 30,
  "read_timeout": 5, "check_timeout": 15,
  "approval_timeout": 50, "approval_poll_interval": 0.5,
  "mode": "enforce", "feedback_level": "with_hint",
  "on_gate_error": "fail_closed", "on_undecidable": "allow", "approval_tools": [],
  "on_unknown_tool": "block"
}

upstream_start_timeout: upstream 프로세스를 띄우고 MCP 초기화가 끝날 때까지 기다리는 시간(초). 1 이상 300 이하.
approval_timeout: 사람의 승인을 기다리는 시간(초). 1 이상 3600 이하. 에이전트 쪽 클라이언트의 제한 시간보다 짧게 둔다.
approval_poll_interval: 그동안 승인 항목을 읽는 간격(초). 0보다 크고 approval_timeout보다 작다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from proxy.proxy import ProxyConfig
from tool_call_guard.service import SERVICE_CONFIG_KEYS, ServiceConfig

SERVICE_KEYS = SERVICE_CONFIG_KEYS
PROXY_KEYS = ("run_name", "session_id", "read_timeout", "check_timeout", "approval_timeout", "approval_poll_interval")
UPSTREAM_KEYS = ("command", "args", "env", "cwd")
UPSTREAM_START_TIMEOUT_DEFAULT = 30.0


class ProxyConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ProxySettings:
    service: ServiceConfig
    proxy: ProxyConfig
    upstream: dict[str, Any]
    db_path: str
    upstream_start_timeout: float = UPSTREAM_START_TIMEOUT_DEFAULT

    def __post_init__(self) -> None:
        seconds = self.upstream_start_timeout
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 1 <= seconds <= 300:
            raise ValueError(f"upstream_start_timeout은 1 이상 300 이하의 초여야 한다: {seconds!r}")


def load_settings(path: Path) -> ProxySettings:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ProxyConfigError(f"설정을 읽을 수 없다: {e}") from e
    if not isinstance(data, dict):
        raise ProxyConfigError("설정은 JSON 객체여야 한다")
    unknown = sorted(set(data) - {*SERVICE_KEYS, *PROXY_KEYS, "upstream", "db_path", "upstream_start_timeout"})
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
            upstream_start_timeout=data.get("upstream_start_timeout", UPSTREAM_START_TIMEOUT_DEFAULT),
        )
    except (TypeError, ValueError) as e:
        raise ProxyConfigError(str(e)) from e
