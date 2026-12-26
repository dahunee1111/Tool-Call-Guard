"""우리 LangGraph 에이전트로 τ²-bench를 실행한다 (9번 3단계).

사용법 (저장소 루트에서):
    PYTHONUTF8=1 uv run python -m eval.run_tau2 --condition A -- \\
        --domain airline --task-split-name train --communicate-scorer substring \\
        --agent-llm <모델> --agent-llm-args '{...}' --user-llm <모델> --user-llm-args '{...}' \\
        --task-ids 0 1 --num-trials 1 --save-to <실행 이름> [--dry-run]

`--` 뒤는 `tau2 run`의 인자 그대로다. 이 스크립트가 하는 일:
1. 인자를 확인한다 (CLAUDE.md 절대 규칙 6, 7: substring 채점, train 분할. 시험 집합 과제 거부.
   --save-to 필수, 이어서 실행(resume) 금지, --workers 금지). 커밋하지 않은 변경이 있으면 거부한다
   (--dry-run과 --allow-dirty는 예외). 실행 설정 파일의 커밋이 실제 실행 코드와 같게 하기 위해서다.
   Windows에서 UTF-8 모드(PYTHONUTF8=1)가 아니면 거부한다 (--dry-run은 예외). τ²-bench가 결과 파일을
   저장할 때 cp949 인코딩 오류가 나서, 모델을 다 부른 뒤에 실패하기 때문이다.
   external/tau2-bench가 고정 커밋(eval/tau2_version.py)이 아니면 거부한다.
   --wiring-check(또는 배선 확인 게이트를 붙이는 --wiring-gate)를 주면 배선 확인 실행으로 표시한다.
   external/tau2-bench의 추적되는 파일에 변경이 있으면 거부한다 (τ²-bench 원본을 고치지 않는다. --dry-run은 예외).
   --max-retries 0이 없거나, 에이전트와 사용자 모델 인자에 호출 단위 재시도 인자(CALL_RETRY_ARGS)나
   출력 상한(MAX_TOKENS_ARGS)이 없거나 값이 다르면 거부한다.

--builtin-agent를 주면 τ²-bench 내장 에이전트(llm_agent)로 실행한다 (조건 tau2_llm_agent, 참고값).
같은 인자 검사와 실행 설정 파일을 적용하고, 게이트와 판정 기록은 없다.

--final-test는 시험 집합 최종 측정이다 (docs/pre-test-freeze.md). --task-split-name test와 함께일 때만 시험 집합이 열리고,
하나만 있으면 거부한다. 조건(A, B, E), 과제 20개, 실행 이름, 모든 설정과 코드가 동결 값(eval/frozen.py)과 같고
pre-test-freeze 태그가 지금 커밋의 조상이어야 한다. 배선 확인, 내장 에이전트, --allow-dirty와 함께 쓸 수 없다.

2. 게이트 등록기(측정 모드: StateFailurePolicy.RAISE)를 만들고 에이전트 설정을 넣고 등록한다.
3. 실행 설정 파일을 결과 옆에 저장한다: <결과 폴더>/tool_call_guard/run_settings.json
   (판정 기록은 같은 폴더의 decisions.jsonl).
   모델 호출 기록(calls.jsonl, eval/call_log.py)도 같은 폴더에 남긴다. 모든 실행(내장 에이전트 포함)에 켠다.
4. `--agent tcg_langgraph`를 붙여 τ²-bench CLI(tau2.cli.main)를 그대로 부른다.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.graph import CONDITIONS, DEFAULT_MAX_REPLANS
from agents.tau2_agent import AGENT_NAME, IMPLEMENTED_CONDITIONS, RunSettings, configure, register

BUILTIN_AGENT = "llm_agent"  # τ²-bench 내장 에이전트
BUILTIN_CONDITION = "tau2_llm_agent"  # 요약 코드의 조건 이름 (eval/records.py CONDITIONS)
from eval import call_log, frozen
from eval.code_hash import measured_code_sha256
from eval.splits import REPO_ROOT, TEST, SplitError, dev_task_ids, test_task_ids
from eval.tau2_version import TAU2_COMMIT
from eval.wiring_gates import WIRING_GATES, WIRING_PREFIX
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, StateFailurePolicy

GUARD_DIR = "tool_call_guard"

# 재시도 설정 (docs/design.md 8절 "오류로 끝난 시행과 재시도" 3-4번, 사용자 결정 2026-12-21).
# 시행 단위 재시도는 끈다: 빈 응답처럼 모델 출력 때문에 실패한 시행을 다시 돌려 그 실패를 지우기 때문이다.
# 전송 장애는 호출 단위로 버틴다: 모든 모델 인자에 아래 값을 넣는다. 재시도 간격 0, 1, 2, 4, 8, 10, 10...초의 합 125초.
# (빈 응답과 깨진 도구 인자는 호출 단위에서 다시 보내지 않는다. 로컬 가짜 서버로 확인.)
REQUIRED_MAX_RETRIES = 0
CALL_RETRY_ARGS = {"num_retries": 16, "retry_strategy": "exponential_backoff_retry"}

# 출력 상한 (docs/design.md 8절 "출력 상한", 사용자 결정 2026-12-21). 없으면 LiteLLM이 Claude 5.5 모델에 128,000을 넣는다.
# 호출 하나의 최악 비용을 막고, 끝나지 않는 출력이 시간 초과(전송 장애)로 분류되는 것을 막는다.
MAX_TOKENS_ARGS = {"max_tokens": 8192}
REQUIRED_LLM_ARGS = {**CALL_RETRY_ARGS, **MAX_TOKENS_ARGS}
# 같은 상한을 다른 이름으로 덮어쓰는 인자. 함께 있으면 실제 상한이 max_tokens와 달라질 수 있어 거부한다.
MAX_TOKENS_ALIASES = ("max_completion_tokens", "num_predict")


class RunConfigError(Exception):
    """실행 인자가 프로젝트 규칙에 맞지 않는다."""


def parse_tau2_args(tau2_argv: list[str]) -> argparse.Namespace:
    from tau2.cli import add_run_args

    parser = argparse.ArgumentParser(prog="tau2 run", add_help=False)
    add_run_args(parser)
    return parser.parse_args(tau2_argv)


def validate(
    tau2_argv: list[str], args: argparse.Namespace, *, wiring_gate: str | None = None, wiring_check: bool = False,
    final_test: bool = False,
) -> None:
    if any(a == "--agent" or a.startswith("--agent=") for a in tau2_argv):
        raise RunConfigError("--agent는 주지 않는다. 이 스크립트가 --agent tcg_langgraph(또는 --builtin-agent면 llm_agent)를 붙인다.")
    if args.domain != ["airline"]:
        raise RunConfigError(f"항공 도메인만 지원한다: {args.domain}")
    if args.communicate_scorer != "substring":
        raise RunConfigError("--communicate-scorer substring이 필요하다 (CLAUDE.md 절대 규칙 6)")
    if final_test and args.task_split_name != TEST:
        raise RunConfigError(f"--final-test에는 --task-split-name {TEST}가 필요하다 (지금 {args.task_split_name})")
    if not final_test and args.task_split_name == TEST:
        raise RunConfigError("시험 집합은 --final-test와 --task-split-name test를 함께 줄 때만 열린다. 개발 실행은 train이다 (CLAUDE.md 절대 규칙 7)")
    if not final_test and args.task_split_name != "train":
        raise RunConfigError("개발 실행에는 --task-split-name train이 필요하다 (CLAUDE.md 절대 규칙 7)")
    if not args.save_to:
        raise RunConfigError("--save-to가 필요하다 (실행 설정 파일과 판정 기록을 결과 옆에 두기 위해)")
    if args.workers:
        raise RunConfigError("--workers는 쓸 수 없다. 에이전트 등록이 다른 프로세스에 보이지 않는다.")
    if args.task_ids and not final_test:
        dev_task_ids(args.task_ids)  # 시험 집합 과제나 모르는 ID가 섞이면 예외
    if args.max_retries != REQUIRED_MAX_RETRIES:
        raise RunConfigError(
            f"--max-retries {REQUIRED_MAX_RETRIES}이 필요하다 (지금 {args.max_retries}). 시행 재시도는 모델 출력 실패를 지운다 "
            "(docs/design.md 8절)."
        )
    for role, llm_args in (("--agent-llm-args", args.agent_llm_args), ("--user-llm-args", args.user_llm_args)):
        missing = {k: v for k, v in REQUIRED_LLM_ARGS.items() if not isinstance(llm_args, dict) or llm_args.get(k) != v}
        if missing:
            raise RunConfigError(
                f"{role}에 호출 단위 재시도 인자와 출력 상한이 필요하다: {json.dumps(missing)} (지금 {json.dumps(llm_args)}). "
                "모든 조건과 내장 에이전트에 같게 넣는다 (docs/design.md 8절)."
            )
        aliases = [k for k in MAX_TOKENS_ALIASES if k in llm_args]
        if aliases:
            raise RunConfigError(f"{role}에 {', '.join(aliases)}를 넣지 않는다. 출력 상한은 max_tokens로만 정한다 (docs/design.md 8절).")
    if (wiring_check or wiring_gate is not None) and not args.save_to.startswith(WIRING_PREFIX):
        raise RunConfigError(
            f"배선 확인 실행(--wiring-check, --wiring-gate)은 --save-to가 {WIRING_PREFIX}로 시작해야 한다 (측정이 아님을 표시)"
        )


def validate_final_test(args: argparse.Namespace, condition: str) -> None:
    """최종 측정의 인자: 조건, 실행 이름, 과제 20개, 그 밖의 모든 tau2 인자가 동결 값과 같은가."""
    if condition not in frozen.CONDITIONS:
        raise RunConfigError(f"최종 측정의 조건은 {', '.join(frozen.CONDITIONS)}뿐이다: {condition}")
    if not frozen.is_run_name(args.save_to, condition):
        raise RunConfigError(
            f"최종 측정의 --save-to는 d<두 자리 일>_{condition}_test 꼴이어야 한다 (다시 돌릴 때만 끝에 _r2, _r3): {args.save_to}"
        )
    expected_ids = test_task_ids()
    if list(args.task_ids or []) != expected_ids:
        raise RunConfigError(
            f"--task-ids가 시험 집합 {len(expected_ids)}개와 다르다. 분할 파일의 순서대로 모두 준다: {' '.join(expected_ids)}"
        )
    # 우리가 따로 보지 않는 tau2 인자(예: --max-errors)까지, 동결 명령을 해석한 값과 모두 비교한다
    expected = vars(parse_tau2_args(frozen.tau2_argv(args.save_to, expected_ids)))
    different = [f"{k}: {v!r} (동결 값: {expected.get(k)!r})" for k, v in vars(args).items() if k != "dry_run" and v != expected.get(k)]
    if different:
        raise RunConfigError("tau2 인자가 동결 값과 다르다: " + "; ".join(different))


def run_gates(wiring_gate: str | None = None) -> list:
    """이 실행에 등록할 게이트: 측정용 ALL_GATES, 배선 확인이면 그 게이트를 더한다."""
    gates = list(ALL_GATES)
    if wiring_gate is not None:
        gates.append(WIRING_GATES[wiring_gate]())
    return gates


def build_registry(wiring_gate: str | None = None) -> GateRegistry:
    registry = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    for gate in run_gates(wiring_gate):
        registry.register(gate)
    return registry


# 추적되지 않는 새 파일 중 실행 코드로 보는 것: 이 폴더 아래의 .py
UNTRACKED_CODE_DIRS = ("src", "eval")


def our_commit(root: Path = REPO_ROOT) -> tuple[str | None, bool | None]:
    """(커밋 해시, 커밋하지 않은 변경이 있는가).

    변경: 추적되는 파일의 변경, 그리고 src/와 eval/ 아래의 추적되지 않는 .py 파일.
    (추적되지 않는 다른 파일, 예를 들어 결과 폴더나 메모는 실행 코드가 아니므로 보지 않는다.)
    """

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout

    try:
        head = git("rev-parse", "HEAD")
        tracked = git("status", "--porcelain", "--untracked-files=no")
        untracked = git("status", "--porcelain", "--untracked-files=all", "--", *UNTRACKED_CODE_DIRS)
    except (OSError, subprocess.CalledProcessError):
        return None, None
    new_code = [
        line for line in untracked.splitlines() if line.startswith("?? ") and line.rstrip().strip('"').endswith(".py")
    ]
    return head.strip() or None, bool(tracked.strip()) or bool(new_code)


def tau2_dirty(root: Path = REPO_ROOT / "external" / "tau2-bench") -> bool | None:
    """external/tau2-bench의 추적되는 파일에 변경이 있는가. 확인하지 못하면 None.

    추적되지 않는 파일(τ²-bench가 data/simulations/에 쓰는 결과 등)은 보지 않는다.
    """
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=root, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return bool(out.stdout.strip())


def tau2_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT / "external" / "tau2-bench", capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def run_settings(
    *,
    condition: str,
    max_replans: int,
    tau2_argv: list[str],
    args: argparse.Namespace,
    registry: GateRegistry,
    wiring_gate: str | None = None,
    wiring_check: bool = False,
) -> dict[str, Any]:
    """실행 설정. condition이 tau2_llm_agent(내장 에이전트)면 registry는 None이고 게이트 항목은 비어 있다."""
    commit, dirty = our_commit()
    builtin = condition == BUILTIN_CONDITION
    spec = None if builtin else CONDITIONS[condition]
    return {
        "run_name": args.save_to,
        "condition": condition,
        "mode": None if builtin else spec.mode.value,
        "feedback_level": spec.feedback_level.value if spec and spec.feedback_level else None,
        "agent": BUILTIN_AGENT if builtin else AGENT_NAME,
        "agent_llm": args.agent_llm,
        "agent_llm_args": args.agent_llm_args,
        "user": args.user,
        "user_llm": args.user_llm,
        "user_llm_args": args.user_llm_args,  # None이면 τ²-bench 기본값. 실제 값은 결과 파일의 info에 있다
        "max_replans": None if builtin else max_replans,
        "max_steps": args.max_steps,
        "num_trials": args.num_trials,
        "seed": args.seed,
        "task_split_name": args.task_split_name,
        "task_ids": args.task_ids,
        "communicate_scorer": args.communicate_scorer,
        "max_concurrency": args.max_concurrency,
        "max_retries": args.max_retries,
        "state_failure_policy": None if builtin else registry.on_state_unavailable.value,
        "gates": [] if builtin else sorted(f"{g.gate_id}@{g.version}" for g in run_gates(wiring_gate)),
        # 배선 확인 실행 표시. true면 요약 코드가 측정 결과로 집계하지 않는다.
        "wiring_check": wiring_check or wiring_gate is not None,
        "wiring_gates": [] if wiring_gate is None else [f"{g.gate_id}@{g.version}" for g in run_gates(wiring_gate)[len(ALL_GATES):]],
        "gate_set_fingerprint": None if builtin else registry.fingerprint(),
        # 조건 B만: 시스템 프롬프트 끝에 붙인 정책 인용의 해시 (agents/policy_reminders.py). 그 밖의 조건은 None.
        "prompt_addendum_sha256": prompt_addendum_sha256() if spec is not None and spec.prompt_addendum else None,
        # 측정에 쓰이는 코드(src/tool_call_guard, src/agents)의 해시. 조건 간 비교는 이 값이 같은 실행끼리만 한다.
        "measured_code_sha256": measured_code_sha256(),
        "our_commit": commit,
        "our_commit_dirty": dirty,
        "tau2_commit": tau2_commit(),
        "tau2_dirty": tau2_dirty(),
        # 모델 호출 기록 파일 (이 파일과 같은 폴더). 요약 코드는 이 값이 있는데 파일이 없으면 거부한다.
        "call_log": call_log.FILE_NAME,
        "langgraph_version": importlib.metadata.version("langgraph"),
        "tau2_argv": tau2_argv,
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def prompt_addendum_sha256() -> str:
    """조건 B의 정책 인용 해시. 에이전트가 받는 정책과 같은 파일(τ²-bench AIRLINE_POLICY_PATH)로 만든다."""
    from tau2.domains.airline.utils import AIRLINE_POLICY_PATH

    from agents.policy_reminders import addendum_sha256, build_addendum

    return addendum_sha256(build_addendum(Path(AIRLINE_POLICY_PATH).read_text(encoding="utf-8")))


def utf8_ready() -> bool:
    """τ²-bench가 결과 파일을 저장할 수 있는가. Windows에서는 UTF-8 모드여야 한다 (CLAUDE.md 작업 방식)."""
    return sys.platform != "win32" or bool(sys.flags.utf8_mode)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv:
        print(
            "사용법: python -m eval.run_tau2 (--condition <A|C|D|E> [--max-replans N] | --builtin-agent) -- <tau2 run 인자>",
            file=sys.stderr,
        )
        return 2
    split_at = argv.index("--")
    ours, tau2_argv = argv[:split_at], argv[split_at + 1 :]

    parser = argparse.ArgumentParser(description="우리 LangGraph 에이전트로 τ²-bench 실행")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--condition", choices=IMPLEMENTED_CONDITIONS, help="우리 에이전트(tcg_langgraph)의 조건")
    which.add_argument(
        "--builtin-agent", action="store_true",
        help="τ²-bench 내장 에이전트(llm_agent)로 실행한다 (조건 tau2_llm_agent, 참고값). 게이트와 판정 기록은 없다.",
    )
    parser.add_argument("--max-replans", type=int, default=None, help=f"재계획 한도 R (기본 {DEFAULT_MAX_REPLANS})")
    parser.add_argument(
        "--allow-dirty", action="store_true",
        help="커밋하지 않은 변경이 있어도 실행한다 (실행 설정 파일에 기록된다). 측정에는 쓰지 않는다.",
    )
    parser.add_argument(
        "--wiring-gate", choices=sorted(WIRING_GATES),
        help="배선 확인용 게이트를 붙인다 (eval/wiring_gates.py). 측정 결과로 집계되지 않는다. --save-to는 wiring_으로 시작해야 한다.",
    )
    parser.add_argument(
        "--wiring-check", action="store_true",
        help="게이트를 붙이지 않고 배선 확인 실행으로 표시한다. 측정 결과로 집계되지 않는다. --save-to는 wiring_으로 시작해야 한다.",
    )
    parser.add_argument(
        "--final-test", action="store_true",
        help="시험 집합 최종 측정. --task-split-name test와 함께만 쓴다. 설정이 동결 값(eval/frozen.py)과 다르면 거부한다.",
    )
    opts = parser.parse_args(ours)
    if opts.final_test:
        forbidden = [flag for flag, given in (
            ("--wiring-check", opts.wiring_check), ("--wiring-gate", opts.wiring_gate is not None),
            ("--builtin-agent", opts.builtin_agent), ("--allow-dirty", opts.allow_dirty),
        ) if given]
        if forbidden:
            parser.exit(1, f"실행 거부: --final-test와 함께 쓸 수 없다: {', '.join(forbidden)}\n")
    if opts.builtin_agent and (opts.max_replans is not None or opts.wiring_gate is not None):
        parser.exit(1, "실행 거부: --builtin-agent에는 --max-replans와 --wiring-gate를 쓸 수 없다 (게이트가 없다)\n")
    condition = BUILTIN_CONDITION if opts.builtin_agent else opts.condition
    max_replans = DEFAULT_MAX_REPLANS if opts.max_replans is None else opts.max_replans

    from tau2.utils.utils import DATA_DIR

    try:
        args = parse_tau2_args(tau2_argv)
        validate(tau2_argv, args, wiring_gate=opts.wiring_gate, wiring_check=opts.wiring_check, final_test=opts.final_test)
        if opts.final_test:
            validate_final_test(args, condition)
    except (RunConfigError, SplitError) as e:
        parser.exit(1, f"실행 거부: {type(e).__name__}: {e}\n")

    run_dir = Path(DATA_DIR) / "simulations" / args.save_to
    guard_dir = run_dir / GUARD_DIR
    if not args.dry_run and run_dir.exists():
        parser.exit(1, f"실행 거부: 결과 폴더가 이미 있다 (이어서 실행하지 않는다): {run_dir}\n")

    registry = None if opts.builtin_agent else build_registry(opts.wiring_gate)
    settings = run_settings(
        condition=condition, max_replans=max_replans, tau2_argv=tau2_argv, args=args, registry=registry,
        wiring_gate=opts.wiring_gate, wiring_check=opts.wiring_check,
    )
    settings["allow_dirty"] = opts.allow_dirty
    if opts.final_test:
        different = frozen.problems(settings, condition)
        if different:
            parser.exit(1, "실행 거부: 실행 설정이 동결 값과 다르다 (docs/pre-test-freeze.md):\n" + "".join(f"- {d}\n" for d in different))
        if not frozen.tag_is_ancestor():
            parser.exit(1, f"실행 거부: {frozen.FREEZE_TAG} 태그가 없거나 지금 커밋의 조상이 아니다\n")
    if settings["tau2_commit"] != TAU2_COMMIT:
        parser.exit(
            1, f"실행 거부: external/tau2-bench가 고정 커밋이 아니다: {settings['tau2_commit']} (고정: {TAU2_COMMIT})\n"
        )
    if settings["tau2_dirty"] is not False and not args.dry_run:
        reason = "추적되는 파일에 변경이 있다" if settings["tau2_dirty"] else "git 상태를 확인하지 못했다"
        parser.exit(1, f"실행 거부: external/tau2-bench의 {reason}. τ²-bench 원본은 고치지 않는다.\n")
    if settings["our_commit_dirty"] is not False and not (args.dry_run or opts.allow_dirty):
        reason = "커밋하지 않은 변경이 있다" if settings["our_commit_dirty"] else "git 상태를 확인하지 못했다"
        parser.exit(1, f"실행 거부: {reason}. 커밋한 뒤 실행하거나, 개발 확인용이면 --allow-dirty를 준다.\n")
    if not args.dry_run and not utf8_ready():
        parser.exit(1, "실행 거부: Windows에서는 PYTHONUTF8=1을 붙여 실행한다 (결과 파일 저장 중 cp949 오류 방지).\n")
    if not opts.builtin_agent:
        configure(
            RunSettings(
                run_name=args.save_to,
                condition=condition,
                registry=registry,
                decision_log_path=guard_dir / "decisions.jsonl",
                our_commit=settings["our_commit"],
                max_replans=max_replans,
            )
        )
        register()

    if not args.dry_run:
        guard_dir.mkdir(parents=True)
        if not opts.builtin_agent:
            # 판정 기록 파일을 미리 만든다. 쓰기 호출이 한 번도 없던 실행(빈 파일)과 파일이 빠진 경우를 구분한다.
            (guard_dir / "decisions.jsonl").touch()
        (guard_dir / "run_settings.json").write_text(
            json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    else:
        print("[dry-run] 실행 설정 (저장하지 않음):")
        print(json.dumps(settings, ensure_ascii=False, indent=2))

    from tau2.cli import main as tau2_main

    if not args.dry_run:
        import tau2.utils.llm_utils  # noqa: F401  (import할 때 LiteLLM의 콜백 목록을 비우므로 먼저 부른다)

        call_log.install(guard_dir / call_log.FILE_NAME)
    sys.argv = ["tau2", "run", "--agent", BUILTIN_AGENT if opts.builtin_agent else AGENT_NAME, *tau2_argv]
    try:
        tau2_main()
    finally:
        configure(None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
