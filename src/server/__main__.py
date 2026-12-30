"""가드 서버 실행 (뼈대).

    PYTHONPATH=src uv run python -m server --config server.json

상태 소스는 설정의 state_snapshot(τ²-bench 항공 db.json 형식, 읽기만 함)이다. 모델을 부르지 않는다.
키는 환경 변수 TCG_AGENT_KEY(판정 요청)와 TCG_OPERATOR_KEY(기록 조회, 승인)로만 받는다. .env 파일은 읽지 않는다.
키를 만드는 법: python -c "import secrets; print(secrets.token_urlsafe(32))"
모델 키(ANTHROPIC_API_KEY)와 다른 것이다. 이 서버는 모델 키를 쓰지 않는다.
키가 없으면 루프백에만 묶을 수 있고, 쓸 수 있는 것은 /health와 보고용 API뿐이다.
보고용 API는 시작할 때 설정의 results_dir을 한 번 읽는다. 결과 파일이 없거나 맞지 않으면 시작하지 않는다.
results_dir이 null이면 보고용 API 없이 뜬다. site_dir이 있으면 빌드한 웹을 /에서 함께 내준다.
이미지에는 .git이 없어서, 커밋은 환경 변수 TCG_COMMIT으로 받는다. 없거나 비어 있으면 저장소에서 읽는다.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Mapping


def commit_from_env(environ: Mapping[str, str]) -> str | None:
    from server.config import ServerConfigError

    commit = environ.get("TCG_COMMIT", "")
    if commit and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ServerConfigError("TCG_COMMIT은 소문자 16진수 40자여야 한다")
    return commit or None


def start(argv: list[str] | None = None) -> None:
    import uvicorn

    from server.airline import airline_gate_infos
    from server.app import create_app
    from server.auth import Keys
    from server.config import ServerConfigError, check_bind, check_site_dir, load_settings
    from server.report import build_report
    from server.store import Store
    from tool_call_guard.airline.service import SnapshotToolCaller, build_airline_service
    from tool_call_guard.provenance import repo_commit

    parser = argparse.ArgumentParser(description="Tool Call Guard 가드 서버")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)

    keys = Keys.from_env(os.environ)
    settings = load_settings(args.config)
    check_bind(settings.host, keys)
    our_commit = commit_from_env(os.environ) or repo_commit()
    if settings.site_dir is not None:
        check_site_dir(settings.site_dir)
    try:
        db = json.loads(settings.state_snapshot.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ServerConfigError(f"state_snapshot을 읽을 수 없다: {e}") from e
    service = build_airline_service(SnapshotToolCaller(db), settings.service, our_commit=our_commit)
    report = None if settings.results_dir is None else build_report(settings.results_dir, airline_gate_infos())
    store = Store(settings.db_path)
    app = create_app(service, store, report, keys=keys, cors_origins=settings.cors_origins,
                     approval_timeout=settings.approval_timeout, site_dir=settings.site_dir)
    # 닫아야 -wal 파일이 본 파일에 합쳐진다. uvicorn은 멈춘 뒤 받은 신호를 다시 일으켜 프로세스를 끝내므로,
    # uvicorn.run 뒤에 적은 코드는 돌지 않을 수 있다. 요청이 모두 끝난 뒤에 불리는 종료 단계에서 닫는다
    app.router.add_event_handler("shutdown", store.close)
    print(f"가드 서버: {settings.host}:{settings.port}, {keys!r}, 보고용 API {'있음' if report else '없음'}, "
          f"CORS 출처 {list(settings.cors_origins)}" + (f", 사이트 {settings.site_dir}" if settings.site_dir else ""), flush=True)
    uvicorn.run(app, host=settings.host, port=settings.port, server_header=False)


def main(argv: list[str] | None = None) -> None:
    """시작하지 못하면 이유 한 줄을 표준 오류에 쓰고 코드 1로 끝낸다. 우리가 낸 오류만 이렇게 하고, 버그는 traceback을 남긴다."""
    from server.auth import KeyConfigError
    from server.config import ServerConfigError
    from server.report_files import ReportDataError
    from server.store import StoreFileError
    from tool_call_guard.service import ServiceConfigError

    try:
        start(argv)
    except (KeyConfigError, ServerConfigError, ServiceConfigError, ReportDataError, StoreFileError) as e:
        raise SystemExit("가드 서버를 시작하지 못했다: " + " ".join(str(e).split())) from None


if __name__ == "__main__":
    main()
