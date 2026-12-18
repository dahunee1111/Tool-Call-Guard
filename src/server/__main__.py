"""가드 서버 실행 (뼈대).

    PYTHONPATH=src uv run python -m server --config server.json

상태 소스는 설정의 state_snapshot(τ²-bench 항공 db.json 형식, 읽기만 함)이다. 모델을 부르지 않는다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


def _our_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    from server.app import create_app
    from server.config import load_settings
    from server.store import Store
    from tool_call_guard.airline.service import SnapshotToolCaller, build_airline_service

    parser = argparse.ArgumentParser(description="Tool Call Guard 가드 서버")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)

    settings = load_settings(args.config)
    db = json.loads(settings.state_snapshot.read_text(encoding="utf-8"))
    service = build_airline_service(SnapshotToolCaller(db), settings.service, our_commit=_our_commit())
    app = create_app(service, Store(settings.db_path))
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
