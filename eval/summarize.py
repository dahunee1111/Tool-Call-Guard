"""τ²-bench 결과 파일을 요약해 results/dev/에 저장하고 집계표를 출력한다.

사용법 (저장소 루트에서):
    PYTHONUTF8=1 uv run python -m eval.summarize <results.json> --condition A --run-name <이름> \
        [--decisions <판정 기록>] [--retry-log <실행 로그>] [--out-dir results/dev] [--force]

조건 A-E는 판정 기록이 필요하다. 주지 않으면 결과 파일 옆의 tool_call_guard/decisions.jsonl을 쓴다.
모든 실행은 결과 파일 옆의 tool_call_guard/run_settings.json이 필요하다 (eval.run_tau2가 만든다.
내장 에이전트도 eval.run_tau2 --builtin-agent로 실행한다). 내장 에이전트 실행에는 판정 기록이 없다.

비용의 기준은 결과 파일 옆의 호출 기록(tool_call_guard/calls.jsonl)이다. 메시지별 합산과 τ²-bench 기록값은 대조용이다.

배선 확인 실행(--wiring-gate로 돈 실행)은 측정 결과로 요약하지 않는다. --wiring-check를 주면 화면에만
출력하고 파일로 저장하지 않는다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from eval import call_log
from eval.records import CONDITIONS, GUARDED_CONDITIONS, RecordError, load_results, summarize_results
from eval.splits import REPO_ROOT, SplitError

DEFAULT_OUT_DIR = REPO_ROOT / "results" / "dev"


def write_summary(data: dict, out_path: Path, *, force: bool = False) -> None:
    if out_path.exists() and not force:
        raise RecordError(f"이미 있는 요약 파일이다: {out_path}. 덮어쓰려면 --force를 준다.")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cost_lines(c: dict | None) -> list[str]:
    """비용의 기준(호출 기록)과 대조. 차이가 끊긴 시행의 비용인지 보이게 나눈다."""
    if c is None:
        return ["비용: 호출 기록 없음 (호출 기록을 넣기 전의 실행). 끊긴 시행의 비용은 알 수 없다."]
    log, tau2 = c["log"], c["tau2_cost"]
    return [
        f"비용 (호출 기록, 기준): ${log['cost_usd']:.4f}  |  대조: 메시지별 합산 ${c['message_cost']:.4f}, "
        f"τ²-bench 기록값 {'없음' if tau2 is None else f'${tau2:.4f}'}",
        f"차이 ${c['difference']:.4f} = 메시지에 없는 호출 {c['lost_calls']}개 ${c['lost_cost']:.4f} (끊긴 시행 {c['n_infra_trials']}개)"
        f" + 단가 계산 차이 ${c['price_difference']:.4f}",
        f"호출 기록: 호출 {log['calls']}  |  호출당 최대 입력 {log['max_prompt_tokens']:,}  |  10만 토큰을 넘은 호출 {log['long_input_calls']}"
        f"  |  실패한 호출 {log['failed_calls']} (토큰과 비용을 모른다)",
        *(f"경고: {w}" for w in c["warnings"]),
    ]


def format_table(data: dict) -> str:
    agg = data["aggregate"]

    def rate(value: float | None) -> str:
        return "-" if value is None else f"{value:.1%}"

    def max_input(role: str) -> str:
        tokens = agg[f"{role}_usage"]["max_prompt_tokens"]
        num_ctx = (data.get(f"{role}_llm_args") or {}).get("num_ctx")
        return f"{tokens:,}" + (f" / num_ctx {num_ctx:,} ({tokens / num_ctx:.0%})" if num_ctx else "")

    def capped(role: str) -> str:
        n = agg[f"{role}_usage"]["capped_calls"]
        return "상한 없음" if n is None else str(n)

    lines = []
    if not data.get("measurement", True):
        lines += ["*** 배선 확인용 실행: 측정 결과가 아니다. 결과표에 쓰지 않는다. ***"]
    lines += [
        f"실행: {data['run_name']}  조건: {data['condition']}  에이전트: {data['agent_llm']}  사용자: {data['user_llm']}",
        f"시행 {agg['n_trials']}  |  최종 통과 {agg['n_passed']} ({rate(agg['pass_rate'])})"
        f"  |  DB 통과 {agg['n_db_passed']} ({rate(agg['db_pass_rate'])})"
        f"  |  채점 안 됨 {agg['n_not_scored']}",
        "종료 사유: " + ", ".join(f"{k} {v}" for k, v in agg["termination_counts"].items()),
        f"토큰 (입력/출력): 에이전트 {agg['agent_usage']['prompt_tokens']:,}/{agg['agent_usage']['completion_tokens']:,}"
        f"  사용자 {agg['user_usage']['prompt_tokens']:,}/{agg['user_usage']['completion_tokens']:,}"
        f"  |  메시지별 합산 비용 ${agg['total_cost']:.4f}",
        *cost_lines(data.get("call_costs")),
        "재시도: " + ("로그 없음" if agg["n_retries"] is None else f"{agg['n_retries']}회")
        + f"  |  컨텍스트 한도 근접 시행: {agg['n_near_context_limit']}",
        f"한 호출의 최대 입력 토큰: 에이전트 {max_input('agent')}  |  사용자 {max_input('user')}",
        f"출력 상한에 걸린 호출: 에이전트 {capped('agent')}  |  사용자 {capped('user')}",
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
    parser.add_argument("--run-settings", type=Path, help="실행 설정 파일 (기본: 결과 파일 옆 tool_call_guard/run_settings.json)")
    parser.add_argument(
        "--wiring-check", action="store_true",
        help="배선 확인 실행을 요약한다. 화면에만 출력하고 저장하지 않는다 (측정 결과 아님).",
    )
    parser.add_argument(
        "--rehearsal-out", type=Path,
        help="총연습: 배선 확인 실행의 요약을 이 폴더에 저장한다 (--wiring-check와 함께만). "
        "results/ 아래와 저장소의 추적되는 곳은 거부한다. 권장: external/tau2-bench/data/simulations/rehearsal",
    )
    args = parser.parse_args(argv)
    if args.rehearsal_out is not None:
        if not args.wiring_check:
            parser.exit(1, "--rehearsal-out은 --wiring-check와 함께만 쓴다 (총연습은 배선 확인 실행이다)\n")
        from eval.rehearsal import RehearsalPathError, check_rehearsal_path

        try:
            rehearsal_dir = check_rehearsal_path(args.rehearsal_out)
        except RehearsalPathError as e:
            parser.exit(1, f"요약 실패: {e}\n")

    retry_log = args.retry_log.read_text(encoding="utf-8", errors="replace") if args.retry_log else None
    saved = None
    try:
        results = load_results(args.results)
        settings_path = args.run_settings or args.results.parent / "tool_call_guard" / "run_settings.json"
        if not settings_path.exists():
            raise RecordError(f"실행 설정 파일이 없다: {settings_path}. eval.run_tau2로 실행한 결과만 요약한다.")
        run_settings = json.loads(settings_path.read_text(encoding="utf-8"))
        decisions = None
        if args.condition in GUARDED_CONDITIONS:
            from tool_call_guard.log import DecisionLog

            path = args.decisions or args.results.parent / "tool_call_guard" / "decisions.jsonl"
            if not path.exists():
                raise RecordError(f"판정 기록이 없다: {path}")
            decisions = DecisionLog(path).read()
        calls = None
        if run_settings.get("call_log"):
            calls_path = args.results.parent / "tool_call_guard" / run_settings["call_log"]
            if not calls_path.exists():
                raise RecordError(f"호출 기록이 없다: {calls_path}")
            calls = call_log.read(calls_path)
        summary = summarize_results(
            results,
            run_name=args.run_name,
            condition=args.condition,
            source_path=args.results,
            retry_log=retry_log,
            decisions=decisions,
            run_settings=run_settings,
            allow_wiring=args.wiring_check,
            calls=calls,
        )
        data = summary.to_dict()
        if data["measurement"]:
            saved = args.out_dir / f"{args.run_name}.json"
            write_summary(data, saved, force=args.force)
        elif args.rehearsal_out is not None:
            data["rehearsal"] = True
            saved = rehearsal_dir / f"{args.run_name}.json"
            write_summary(data, saved, force=args.force)
    except (RecordError, SplitError, call_log.CallLogError) as e:
        parser.exit(1, f"요약 실패: {e}\n")
    if data.get("rehearsal"):
        from eval.rehearsal import BANNER

        print(f"*** {BANNER} ***")
    print(format_table(data))
    if data.get("rehearsal"):
        print(f"\n저장: {saved} ({BANNER}, 커밋하지 않는다)")
    else:
        print(f"\n저장: {saved}" if saved else "\n저장하지 않음 (배선 확인용, 측정 결과 아님)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
