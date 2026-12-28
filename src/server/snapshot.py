"""보고용 응답 전부를 정적 JSON 파일로 저장한다. 공개 사이트가 이 파일을 읽는다.

    PYTHONPATH=src uv run python -m server.snapshot --out <폴더>      스냅숏을 만든다
    PYTHONPATH=src uv run python -m server.snapshot --check           새로 만들어 커밋된 목록과 비교한다 (파일을 남기지 않는다)
    PYTHONPATH=src uv run python -m server.snapshot --write-list      커밋하는 목록(results/snapshot.sha256)을 다시 쓴다

results/의 파일만 읽는다. 포트를 열지 않고, τ²-bench의 데이터, 저장소 파일, 키가 없어도 돈다. 모델을 부르지 않는다.
셋 다 누출 검사(server.leaks)를 먼저 하고, 걸리면 아무것도 쓰지 않는다. 실패하면 이유를 표준 오류에 쓰고 코드 1로 끝낸다.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[2] / "results"


def run(argv: list[str] | None = None) -> str:
    """명령을 하고 끝에 보여 줄 한 줄을 준다."""
    from server.airline import airline_gate_infos
    from server.leaks import Machine, find_leaks
    from server.report import build_report
    from server.report_files import ReportDataError
    from server.snapshot_files import LIST_NAME, SnapshotError, build_info, collect, differences, listing, read_listing, write_snapshot
    from tool_call_guard.provenance import repo_commit

    parser = argparse.ArgumentParser(prog="python -m server.snapshot", description="보고용 응답의 스냅숏")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--out", type=Path, help="스냅숏을 만들 폴더. 없거나, 비었거나, 전에 만든 스냅숏이어야 한다")
    what.add_argument("--check", action="store_true", help="새로 만든 것을 목록과 비교한다. 다르면 코드 1")
    what.add_argument("--write-list", action="store_true", help="목록을 다시 쓴다")
    parser.add_argument("--results", type=Path, default=RESULTS, help="결과 폴더. 목록도 이 폴더의 것을 쓴다 (기본: 이 저장소의 results/)")
    parser.add_argument("--commit", help="build-info.json에 적을 커밋, 40자 (기본: 이 저장소의 HEAD)")
    args = parser.parse_args(argv)
    if args.commit is not None and not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        raise SnapshotError("--commit은 소문자 16진수 40자여야 한다")

    try:
        report = build_report(args.results, airline_gate_infos())
    except ReportDataError as e:
        raise SnapshotError(str(e)) from e
    files = collect(report)
    if leaks := find_leaks(files, Machine.read()):
        raise SnapshotError(f"공개하면 안 되는 것이 {len(leaks)}곳에 있다", *leaks)

    size, listed = f"파일 {len(files)}개, {sum(map(len, files.values())):,}바이트", args.results / LIST_NAME
    if args.check:
        if different := differences(files, read_listing(listed)):
            raise SnapshotError(f"목록과 {len(different)}곳이 다르다. 일부러 바꾼 것이면 --write-list로 다시 쓴다", *different)
        return f"목록과 같다: {size}"
    if args.write_list:
        try:
            listed.write_bytes(listing(files))
        except OSError as e:
            raise SnapshotError(f"목록을 쓰지 못했다: {e}") from e
        return f"목록을 썼다: {size}, {listed}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    write_snapshot(args.out, files, build_info(now, args.commit or repo_commit()))
    return f"스냅숏을 만들었다: {size}, {args.out}"


def main(argv: list[str] | None = None) -> None:
    from server.snapshot_files import SnapshotError

    sys.stdout.reconfigure(errors="replace")  # 콘솔의 인코딩에 없는 글자가 있어도 멈추지 않는다
    try:
        print(run(argv))
    except SnapshotError as e:
        raise SystemExit(f"스냅숏 실패: {e}") from None


if __name__ == "__main__":
    main()
