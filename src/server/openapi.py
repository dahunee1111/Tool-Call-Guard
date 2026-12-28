"""서버 전체(운영 API까지)의 OpenAPI 문서를 파일로 쓴다. 웹의 API 타입을 이 파일에서 만든다.

    PYTHONPATH=src uv run python -m server.openapi              web/openapi.json을 다시 쓴다
    PYTHONPATH=src uv run python -m server.openapi --out <파일>

포트를 열지 않는다. τ²-bench의 데이터, 키, 저장소 파일이 없어도 돈다. 커밋된 파일과 같은지는 tests/test_openapi_file.py가 본다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "web" / "openapi.json"


def document() -> bytes:
    """문서의 바이트. 들여쓰기 2칸, 한글 그대로, LF, 끝에 줄바꿈 하나."""
    from server.airline import airline_gate_infos
    from server.app import create_app
    from server.report import build_report
    from server.store import Store
    from tool_call_guard.airline.service import SnapshotToolCaller, build_airline_service
    from tool_call_guard.service import ServiceConfig

    service = build_airline_service(SnapshotToolCaller({}), ServiceConfig())  # 호출을 판정하지 않으므로 상태가 비어도 된다
    store = Store()  # 메모리
    try:
        app = create_app(service, store, build_report(ROOT / "results", airline_gate_infos()))
        return (json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    finally:
        store.close()


def main(argv: list[str] | None = None) -> None:
    from server.report_files import ReportDataError

    parser = argparse.ArgumentParser(prog="python -m server.openapi", description="OpenAPI 문서를 파일로 쓴다")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    try:
        args.out.write_bytes(document())
    except (OSError, ReportDataError) as e:
        raise SystemExit("OpenAPI 문서를 쓰지 못했다: " + " ".join(str(e).split())) from None


if __name__ == "__main__":
    main()
