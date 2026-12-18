"""τ²-bench 결과 파일을 요약해 results/dev/에 저장하고 집계표를 출력한다.

사용법 (저장소 루트에서):
    PYTHONUTF8=1 uv run python -m eval.summarize <results.json> --condition A --run-name <이름> \
        [--decisions <판정 기록>] [--retry-log <실행 로그>] [--out-dir results/dev] [--force]

조건 A-E는 판정 기록이 필요하다. 주지 않으면 결과 파일 옆의 tool_call_guard/decisions.jsonl을 쓴다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from eval.records import CONDITIONS, GUARDED_CONDITIONS, RecordError, load_results, summarize_results
from eval.splits import REPO_ROOT, SplitError

DEFAULT_OUT_DIR = REPO_ROOT / "results" / "dev"


def write_summary(data: dict, out_path: Path, *, force: bool = False) -> None:
    if out_path.exists() and not force:
        raise RecordError(f"이미 있는 요약 파일이다: {out_path}. 덮어쓰려면 --force를 준다.")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def format_table(data: dict) -> str:
    agg = data["aggregate"]

    def rate(value: float | None) -> str:
        return "-" if value is None else f"{value:.1%}"

    lines = [
        f"실행: {data['run_name']}  조건: {data['condition']}  에이전트: {data['agent_llm']}  사용자: {data['user_llm']}",
        f"시행 {agg['n_trials']}  |  최종 통과 {agg['n_passed']} ({rate(agg['pass_rate'])})"
        f"  |  DB 통과 {agg['n_db_passed']} ({rate(agg['db_pass_rate'])})"
        f"  |  채점 안 됨 {agg['n_not_scored']}",
        "종료 사유: " + ", ".join(f"{k} {v}" for k, v in agg["termination_counts"].items()),
        f"토큰 (입력/출력): 에이전트 {agg['agent_usage']['prompt_tokens']:,}/{agg['agent_usage']['completion_tokens']:,}"
        f"  사용자 {agg['user_usage']['prompt_tokens']:,}/{agg['user_usage']['completion_tokens']:,}"
        f"  |  비용 ${agg['total_cost']:.4f}",
        "재시도: " + ("로그 없음" if agg["n_retries"] is None else f"{agg['n_retries']}회")
        + f"  |  컨텍스트 한도 근접 시행: {agg['n_near_context_limit']}",
    ]
    guard = data.get("guard")
    if guard is not None:
        g = guard["aggregate"]
        lines += [
            f"가드: 검사한 쓰기 호출 {g['checked_calls']}  |  차단 판정 {g['would_block']} (반복 {g['repeated_blocks']},"
            f" 시행 {g['n_trials_with_would_block']}개)  |  실제로 막음 {g['enforced']}  |  함께 보류 {g['withheld']}"
            f" (응답 {g['co_blocked_replies']}개)",
            f"재계획 {g['replans']}  |  R 한도 도달 {g['replan_limit_hits']} (시행 {g['n_trials_with_replan_limit_hit']}개)"
            f"  |  판정 불가: 게이트 {g['undecidable_gate']}, 상태 읽기 실패 {g['undecidable_state_unavailable']}"
            f"  |  버려진 시도의 기록 {g['discarded_records']}줄 ({g['discarded_sim_ids']}개 시도)",
            f"도구 없는 호출 위반 {g['no_tools_violations']} (시행 {g['n_trials_with_no_tools_violation']}개,"
            f" 떼어 낸 호출 {g['dropped_tool_calls']})  |  고정 문장을 넘긴 턴 {g['fallback_texts']}"
            f" (시행 {g['n_trials_with_fallback_text']}개)",
        ]
    lines += [
        "",
        "과제  시행  종료            점수  DB    소통",
    ]
    for t in data["trials"]:
        def score(v: float | None) -> str:
            return "채점안됨" if v is None else f"{v:.1f}"

        lines.append(
            f"{t['task_id']:<5} {str(t['trial']):<5} {t['termination_reason']:<15} "
            f"{score(t['reward']):<5} {score(t['db']):<5} {score(t['communicate'])}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="τ²-bench 결과 파일 요약")
    parser.add_argument("results", type=Path, help="τ²-bench results.json 경로")
    parser.add_argument("--condition", required=True, choices=CONDITIONS)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--retry-log", type=Path, help="τ²-bench 실행 로그 (재시도 기록용)")
    parser.add_argument("--decisions", type=Path, help="판정 기록 (기본: 결과 파일 옆 tool_call_guard/decisions.jsonl)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--force", action="store_true", help="같은 이름의 요약 파일을 덮어쓴다")
    args = parser.parse_args(argv)

    retry_log = args.retry_log.read_text(encoding="utf-8", errors="replace") if args.retry_log else None
    try:
        decisions = None
        if args.condition in GUARDED_CONDITIONS:
            from tool_call_guard.log import DecisionLog

            path = args.decisions or args.results.parent / "tool_call_guard" / "decisions.jsonl"
            if not path.exists():
                raise RecordError(f"판정 기록이 없다: {path}")
            decisions = DecisionLog(path).read()
        results = load_results(args.results)
        summary = summarize_results(
            results,
            run_name=args.run_name,
            condition=args.condition,
            source_path=args.results,
            retry_log=retry_log,
            decisions=decisions,
        )
        data = summary.to_dict()
        write_summary(data, args.out_dir / f"{args.run_name}.json", force=args.force)
    except (RecordError, SplitError) as e:
        parser.exit(1, f"요약 실패: {e}\n")
    print(format_table(data))
    print(f"\n저장: {args.out_dir / (args.run_name + '.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
