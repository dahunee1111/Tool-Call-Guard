"""가드 서버 설정. JSON 파일 하나로 받는다 (요청이 아니라 운영자가 정한다).

예:
{
  "host": "127.0.0.1", "port": 8765, "db_path": "guard.sqlite3",
  "mode": "enforce", "feedback_level": "with_hint",
  "on_gate_error": "fail_closed", "on_undecidable": "allow",
  "approval_tools": ["cancel_reservation", "update_reservation_flights", "book_reservation"],
  "on_unknown_tool": "block",
  "state_snapshot": "external/tau2-bench/data/tau2/domains/airline/db.json",
  "results_dir": "results",
  "site_dir": "web/dist-live",
  "cors_origins": ["http://localhost:5173"],
  "approval_timeout": 50
}

state_snapshot: 가짜 상태 소스(τ²-bench 항공 db.json 형식, 읽기만 한다). 서버에는 실제 MCP 연결을 만들지 않았다 (docs/limitations.md 6절). 실제 상태를 읽어 판정하는 것은 MCP 프록시다.
results_dir: 보고용 API가 읽는 결과 폴더. 없으면 이 저장소의 results/, null이면 보고용 API 없이 뜬다.
site_dir: 빌드한 웹의 폴더. 있으면 /에서 키 없이 내준다. 없으면 API만 있다.
cors_origins: 브라우저에서 이 서버를 부를 수 있는 출처. 없으면 CORS 헤더를 붙이지 않는다.
approval_timeout: /v1/check가 만드는 승인 항목이 만료될 때까지의 시간(초). 1 이상 3600 이하.
키는 여기에 적지 않는다. 환경 변수로만 받는다 (server.auth).
"""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from server.auth import Keys
from tool_call_guard.service import SERVICE_CONFIG_KEYS, ServiceConfig

LOOPBACK_DEFAULT = "127.0.0.1"
APPROVAL_TIMEOUT_DEFAULT = 50.0
RESULTS_DEFAULT = Path(__file__).resolve().parents[2] / "results"
# 브라우저가 보내는 출처의 모양: 방식, 소문자 호스트(또는 [IPv6]), 있으면 포트. 경로와 와일드카드는 없다
ORIGIN = re.compile(r"https?://(?:[a-z0-9_-]+(?:\.[a-z0-9_-]+)*|\[[0-9a-f:.]+\])(?::[0-9]{1,5})?")


class ServerConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ServerSettings:
    service: ServiceConfig
    state_snapshot: Path
    host: str = LOOPBACK_DEFAULT
    port: int = 8765
    db_path: str = "guard.sqlite3"
    results_dir: Path | None = RESULTS_DEFAULT
    site_dir: Path | None = None
    cors_origins: tuple[str, ...] = ()
    approval_timeout: float = APPROVAL_TIMEOUT_DEFAULT
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_cors_origins(self.cors_origins)
        check_approval_timeout(self.approval_timeout)


def check_cors_origins(origins: Sequence[Any]) -> None:
    for origin in origins:
        if not isinstance(origin, str) or not ORIGIN.fullmatch(origin):
            raise ServerConfigError(f"cors_origins의 항목은 http(s)://호스트[:포트]여야 한다 (경로, 끝의 /, * 없음): {origin!r}")


def check_approval_timeout(seconds: Any) -> None:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 1 <= seconds <= 3600:
        raise ServerConfigError(f"approval_timeout은 1 이상 3600 이하의 초여야 한다: {seconds!r}")


def check_site_dir(folder: Path) -> None:
    if not (folder / "index.html").is_file():
        raise ServerConfigError(f"site_dir에 index.html이 없다: {folder}")


def check_bind(host: str, keys: Keys) -> None:
    """루프백이 아닌 주소에 묶으려면 두 키가 모두 있어야 한다."""
    if not _is_loopback(host) and keys.missing():
        raise ServerConfigError(f"루프백이 아닌 주소({host})에 묶으려면 두 키가 모두 필요하다. 없는 환경 변수: {', '.join(keys.missing())}")


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


SERVICE_KEYS = SERVICE_CONFIG_KEYS


def load_settings(path: Path) -> ServerSettings:
    try:
        return _load(path)
    except ServerConfigError:
        raise
    except (OSError, TypeError, ValueError) as e:
        raise ServerConfigError(f"설정을 읽을 수 없다: {e}") from e


def _load(path: Path) -> ServerSettings:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = sorted(set(data) - {*SERVICE_KEYS, "host", "port", "db_path", "state_snapshot", "results_dir", "site_dir", "cors_origins", "approval_timeout"})
    if unknown:
        raise ServerConfigError(f"모르는 설정 항목: {unknown}")
    if "state_snapshot" not in data:
        raise ServerConfigError("state_snapshot이 필요하다 (뼈대의 상태 소스)")
    origins = data.get("cors_origins", [])
    if not isinstance(origins, list):
        raise ServerConfigError("cors_origins는 글자열 목록이어야 한다")
    results_dir = data.get("results_dir", RESULTS_DEFAULT)
    site_dir = data.get("site_dir")
    service = ServiceConfig(**{k: data[k] for k in SERVICE_KEYS if k in data})
    return ServerSettings(
        service=service,
        state_snapshot=Path(data["state_snapshot"]),
        host=data.get("host", LOOPBACK_DEFAULT),
        port=int(data.get("port", 8765)),
        db_path=data.get("db_path", "guard.sqlite3"),
        results_dir=None if results_dir is None else Path(results_dir),
        site_dir=None if site_dir is None else Path(site_dir),
        cors_origins=tuple(origins),
        approval_timeout=data.get("approval_timeout", APPROVAL_TIMEOUT_DEFAULT),
    )
