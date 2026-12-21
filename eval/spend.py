"""실행의 누적 비용을 본다. 실행 중에도 된다 (호출 기록 calls.jsonl만 읽는다).

사용법 (저장소 루트에서. 실행 이름이나 calls.jsonl 경로를 여러 개 줄 수 있다):
    PYTHONUTF8=1 uv run python -m eval.spend <실행 이름> [<실행 이름> ...]

종료 코드: 0 정상, 1 읽을 수 없음, 3 멈춰야 함 (입력이 10만 토큰을 넘은 호출이 있거나 비용을 모르는 호출이 있다).
단계 비용의 3배 상한은 이 명령이 모르므로 사람이 합계와 비교한다 (docs/runbook.md 중단 기준).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from eval import call_log
from eval.prices import LONG_INPUT_TOKENS
from eval.splits import REPO_ROOT

SIMULATIONS = REPO_ROOT / "external" / "tau2-bench" / "data" / "simulations"
STOP = 3


def resolve(target: str, simulations: Path = SIMULATIONS) -> Path:
    path = Path(target)
    return path if path.is_file() else simulations / target / "tool_call_guard" / call_log.FILE_NAME


def format_spend(name: str, s: dict) -> str:
    roles = s["cost_by_role"]
    errors = ", ".join(f"{k} {n}" for k, n in s["errors"].items())
    return "\n".join([
        f"{name}: ${s['cost_usd']:.4f} (에이전트 ${roles['agent']:.4f}, 시뮬레이터 ${roles['user']:.4f}"
        + (f", 역할 모름 ${roles['unknown']:.4f}" if s["unknown_role_calls"] else "") + f")  |  호출 {s['calls']}",
        f"  호출당 최대 입력 {s['max_prompt_tokens']:,}토큰  |  {LONG_INPUT_TOKENS:,}토큰을 넘은 호출 {s['long_input_calls']}"
        f"  |  비용을 모르는 호출 {s['unknown_cost_calls']}  |  실패한 호출 {s['failed_calls']}" + (f" ({errors})" if errors else ""),
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="호출 기록으로 누적 비용을 본다 (실행 중에도 된다)")
    parser.add_argument("runs", nargs="+", help="실행 이름(--save-to) 또는 calls.jsonl 경로")
    args = parser.parse_args(argv)
    everything: list[dict] = []
    try:
        for target in args.runs:
            path = resolve(target)
            if not path.exists():
                raise call_log.CallLogError(f"호출 기록이 없다: {path}")
            records = call_log.read(path)
            everything += records
            print(format_spend(target, call_log.spend(records)))
    except call_log.CallLogError as e:
        parser.exit(1, f"읽을 수 없다: {e}\n")
    total = call_log.spend(everything)
    if len(args.runs) > 1:
        print(format_spend("합계", total))
    if total["long_input_calls"] or total["unknown_cost_calls"]:
        print("멈춘다: 입력이 10만 토큰을 넘은 호출이나 비용을 모르는 호출이 있다 (docs/runbook.md 중단 기준).")
        return STOP
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
