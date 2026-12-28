"""가드 서버 실행 (뼈대).

    PYTHONPATH=src uv run python -m server --config server.json

상태 소스는 설정의 state_snapshot(τ²-bench 항공 db.json 형식, 읽기만 함)이다. 모델을 부르지 않는다.
보고용 API는 시작할 때 설정의 results_dir을 한 번 읽는다. 결과 파일이 없거나 맞지 않으면 시작하지 않는다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    from server.airline import airline_gate_infos
    from server.app import create_app
    from server.config import load_settings
    from server.report import build_report
    from server.store import Store
    from tool_call_guard.airline.service import SnapshotToolCaller, build_airline_service
    from tool_call_guard.provenance import repo_commit

    parser = argparse.ArgumentParser(description="Tool Call Guard 가드 서버")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)

    settings = load_settings(args.config)
    db = json.loads(settings.state_snapshot.read_text(encoding="utf-8"))
    service = build_airline_service(SnapshotToolCaller(db), settings.service, our_commit=repo_commit())
    app = create_app(service, Store(settings.db_path), build_report(settings.results_dir, airline_gate_infos()))
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
