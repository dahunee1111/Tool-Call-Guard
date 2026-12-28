"""가드 서버 설정. JSON 파일 하나로 받는다 (요청이 아니라 운영자가 정한다).

예:
{
  "host": "127.0.0.1", "port": 8765, "db_path": "guard.sqlite3",
  "mode": "enforce", "feedback_level": "with_hint",
  "on_gate_error": "fail_closed", "on_undecidable": "allow",
  "approval_tools": ["cancel_reservation", "update_reservation_flights", "book_reservation"],
  "on_unknown_tool": "block",
  "state_snapshot": "external/tau2-bench/data/tau2/domains/airline/db.json",
  "results_dir": "results"
}

state_snapshot: 뼈대의 가짜 상태 소스(τ²-bench 항공 db.json 형식, 읽기만 한다). 실제 MCP 연결은 25-27일차.
results_dir: 보고용 API가 읽는 결과 폴더. 없으면 이 저장소의 results/다.
"""

from __future__ import annotations

import ipaddress
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tool_call_guard.service import SERVICE_CONFIG_KEYS, ServiceConfig

LOOPBACK_DEFAULT = "127.0.0.1"
RESULTS_DEFAULT = Path(__file__).resolve().parents[2] / "results"


class ServerConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ServerSettings:
    service: ServiceConfig
    state_snapshot: Path
    host: str = LOOPBACK_DEFAULT
    port: int = 8765
    db_path: str = "guard.sqlite3"
    results_dir: Path = RESULTS_DEFAULT
    # 인증이 없으므로 루프백이 아닌 주소에 묶으려면 이 값을 명시적으로 켜야 한다
    allow_non_loopback: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.allow_non_loopback and not _is_loopback(self.host):
            raise ServerConfigError(
                f"인증이 없으므로 루프백 주소에만 묶는다: {self.host}. 정말 필요하면 allow_non_loopback을 켠다."
            )


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


SERVICE_KEYS = SERVICE_CONFIG_KEYS


def load_settings(path: Path) -> ServerSettings:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = sorted(set(data) - {*SERVICE_KEYS, "host", "port", "db_path", "state_snapshot", "allow_non_loopback", "results_dir"})
    if unknown:
        raise ServerConfigError(f"모르는 설정 항목: {unknown}")
    if "state_snapshot" not in data:
        raise ServerConfigError("state_snapshot이 필요하다 (뼈대의 상태 소스)")
    service = ServiceConfig(**{k: data[k] for k in SERVICE_KEYS if k in data})
    return ServerSettings(
        service=service,
        state_snapshot=Path(data["state_snapshot"]),
        host=data.get("host", LOOPBACK_DEFAULT),
        port=int(data.get("port", 8765)),
        db_path=data.get("db_path", "guard.sqlite3"),
        results_dir=Path(data.get("results_dir", RESULTS_DEFAULT)),
        allow_non_loopback=bool(data.get("allow_non_loopback", False)),
    )
