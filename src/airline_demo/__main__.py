"""시연 실행: 정해진 다섯 호출을 프록시로 보내고 결과를 보여 준다. 모델을 부르지 않고 키가 필요 없다.

    PYTHONPATH=src uv run python -m airline_demo --db demo.sqlite3

--db는 가드 서버가 쓰는 것과 같은 파일이다 (예: examples/airline-demo/server.json). 3번과 4번은 운영자가 그 서버에서
승인하거나 거절할 때까지 기다린다. 운영자가 무엇을 고르든, 정하지 않아 만료돼도 끝까지 가면 코드 0이다.
"""

from __future__ import annotations

import argparse
import sys
from functools import partial
from pathlib import Path

import anyio

from airline_demo.client import (
    APPROVAL_TIMEOUT_DEFAULT,
    STAGGER_DEFAULT,
    CallAnswered,
    DemoError,
    ReservationRead,
    Step,
    ToolsListed,
    WaitingForOperator,
    run_demo,
)

WIDTH = 160  # 답의 한 줄에서 보여 주는 길이. 실행된 호출의 답은 예약 JSON 전체가 한 줄이다


def _short(line: str) -> str:
    return line if len(line) <= WIDTH else line[:WIDTH] + "..."


def describe(step: Step) -> str:
    match step:
        case ToolsListed(names):
            return f"프록시에 연결했다. 도구 {len(names)}개"
        case CallAnswered(call, is_error, text):
            lines = text.strip().split("\n")
            shown = lines if is_error else lines[:1]  # 실행되지 않았으면 이유와 고치는 법까지 보여 준다
            return "\n    ".join([f"{call.number}번 {call.tool} {call.target}: {'실행되지 않음' if is_error else '실행됨'}", *map(_short, shown)])
        case WaitingForOperator(_, seconds):
            return f"운영자의 결정을 기다린다 (최대 {seconds:g}초). 시연 순서는 3번 승인, 4번 거절이다"
        case ReservationRead(reservation_id, cabin, status):
            return f"예약 {reservation_id}: 등급 {cabin}, 상태 {status or '없음 (취소되지 않음)'}"


def _seconds(value: str) -> float:
    seconds = float(value)
    if not 0 <= seconds < float("inf"):
        raise ValueError
    return seconds


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m airline_demo", description="Tool Call Guard 시연 클라이언트")
    parser.add_argument("--db", type=Path, required=True, help="가드 서버와 함께 쓰는 SQLite 파일")
    parser.add_argument("--approval-timeout", type=_seconds, default=APPROVAL_TIMEOUT_DEFAULT, help="승인을 기다리는 시간(초)")
    parser.add_argument("--stagger", type=_seconds, default=STAGGER_DEFAULT, help="3번, 4번, 5번을 보내는 간격(초)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(errors="replace")  # 콘솔의 인코딩에 없는 글자가 있어도 멈추지 않는다
    try:
        result = anyio.run(partial(
            run_demo, args.db, approval_timeout=args.approval_timeout, stagger=args.stagger,
            on_step=lambda step: print(describe(step), flush=True),
        ))
    except DemoError as e:
        raise SystemExit(str(e)) from None
    except KeyboardInterrupt:
        print("중단했다. 기다리던 승인 항목은 만료된다", file=sys.stderr)
        raise SystemExit(130) from None
    if result.proxy_log.strip():
        print(f"프록시의 로그:\n{result.proxy_log.rstrip()}", file=sys.stderr)


if __name__ == "__main__":
    main()
