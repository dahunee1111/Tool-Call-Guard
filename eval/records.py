"""τ²-bench 결과 파일(results.json)을 시행별 기록으로 요약하고 집계한다.

규칙 (CLAUDE.md 절대 규칙 3, 6, 8, 9 / docs/design.md 측정 절):
- 시행마다 최종 점수, DB 점수, 소통 점수를 따로 저장한다.
- 중간에 멈춰 `reward_breakdown`이 비어 있는 시행은 0을 채우지 않고 "채점 안 됨"(None)으로 둔다.
  집계에서는 최종 점수와 DB 점수 모두 실패로 센다.
- 비용의 기준은 호출 기록(calls.jsonl, eval/call_log.py)의 합계다. 메시지별 `usage`와 `cost`의 합산, τ²-bench가 시행
  단위로 기록한 값은 대조용으로 따로 남긴다. 시행별 토큰과 비용은 메시지별 합산이다 (호출 기록에는 시행 번호가 없다).
- 기본은 개발 집합 기록만 다룬다. 시험 집합 과제가 섞여 있으면 아무것도 저장하지 않고 예외를 던진다.
  최종 측정(final_test)일 때만 시험 집합 기록을 받는다. 그때는 과제가 시험 집합 20개와 정확히 같고 실행 설정이
  동결 값(eval/frozen.py)과 같아야 한다. 계산은 개발 집합과 같다.
- 채점기가 문자열 일치(substring)가 아니면 거부한다.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tau2.data_model.semantic_communication import CommunicateScorer
from tau2.data_model.simulation import Results, SimulationRun
from tau2.data_model.tasks import RewardType

from eval import call_log, frozen
from eval.failure_classes import ALL_CLASSES as ALL_FAILURE_CLASSES
from eval.failure_classes import CONTEXT_EXCEEDED
from eval.failure_classes import classify as classify_failure
from eval.splits import REPO_ROOT, TEST, Split, assert_dev_only, test_task_ids

# 집계에서 받아들이는 조건 이름. tau2_llm_agent는 τ²-bench 내장 에이전트(참고값)다.
CONDITIONS = ("A", "B", "C", "D", "E", "tau2_llm_agent")
GUARDED_CONDITIONS = ("A", "B", "C", "D", "E")  # 우리 에이전트(LangGraph 루프)로 돈 조건
OUR_AGENT = "tcg_langgraph"  # agents.tau2_agent.AGENT_NAME (결과 파일 info.agent_info.implementation)
BUILTIN_AGENT = "llm_agent"  # τ²-bench 내장 에이전트 (조건 tau2_llm_agent, 참고값)
NEAR_CONTEXT_RATIO = 0.95
PASS_THRESHOLD = 1.0 - 1e-6
INFRA_ERROR = "infrastructure_error"

# τ²-bench runner/progress.py가 시행 재시도 때 콘솔에 찍는 문장: "  Retry n/m for task X: 원인".
# (같은 곳의 WARNING 줄 "failed (attempt n/m)"은 기본 로그 수준에서 콘솔에 찍히지 않는다. 2026-12-21 총연습에서 확인.)
# 원인 문장은 콘솔 폭에서 줄바꿈되어 첫 줄만 남는다. 시행 번호는 없다.
RETRY_LINE = re.compile(r"^\s*Retry (?P<retry>\d+)/(?P<max>\d+) for task (?P<task_id>\S+): ?(?P<error>.*)$")


class RecordError(Exception):
    """결과 파일을 요약할 수 없다 (규칙 위반 또는 형식 문제)."""


# 생성 시간이 이 값을 넘은 호출을 "느린 호출"로 센다 (사용자 결정 2026-12-21). 호출 단위 재시도(LiteLLM num_retries)는
# 어디에도 기록되지 않는다. τ²-bench의 generation_time_seconds는 재시도와 대기를 포함하므로, 느린 호출이 재시도의 신호다.
SLOW_CALL_SECONDS = 30.0


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    max_prompt_tokens: int = 0
    # 메시지의 generation_time_seconds가 SLOW_CALL_SECONDS를 넘은 수. 우리 에이전트는 한 턴의 마지막 호출만
    # 이 값을 남긴다 (재계획 전에 막힌 호출의 생성 시간은 메시지에 없다).
    slow_calls: int = 0
    # 출력 토큰이 상한(모델 인자 max_tokens)에 닿은 호출 수. 재계획 전에 막힌 호출도 센다 (raw_data의 호출별 usage).
    # 상한을 넣지 않은 실행은 None ("0번"과 구별한다). 메시지가 남지 않는 infrastructure_error 시행의 호출은 셀 수 없다.
    capped_calls: int | None = 0

    def add(self, other: "Usage") -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost += other.cost
        self.slow_calls += other.slow_calls
        if self.capped_calls is None or other.capped_calls is None:
            self.capped_calls = None
        else:
            self.capped_calls += other.capped_calls
        self.max_prompt_tokens = max(self.max_prompt_tokens, other.max_prompt_tokens)


@dataclass
class TrialRecord:
    task_id: str
    trial: int | None
    seed: int | None
    termination_reason: str
    scored: bool
    # scored가 False면 세 점수 모두 None("채점 안 됨")이다. 0이 아니다.
    reward: float | None
    db: float | None
    communicate: float | None
    agent: Usage
    user: Usage
    tau2_agent_cost: float | None
    tau2_user_cost: float | None
    near_context_limit: bool
    n_messages: int
    duration_s: float
    error_type: str | None = None
    error: str | None = None
    # infrastructure_error 시행만: 원인 분류 (eval/failure_classes.py). 그 밖의 시행은 None.
    failure_class: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.scored and self.reward is not None and self.reward >= PASS_THRESHOLD

    @property
    def db_passed(self) -> bool:
        return self.scored and self.db is not None and self.db >= PASS_THRESHOLD


@dataclass
class RetryEvent:
    task_id: str
    attempt: int
    max_attempts: int
    error: str


@dataclass
class RunSummary:
    run_name: str
    condition: str
    created_at: str
    source_file: str
    source_sha256: str
    tau2_commit: str | None
    our_commit: str | None
    agent_llm: str | None
    agent_llm_args: dict[str, Any] | None
    user_llm: str | None
    user_llm_args: dict[str, Any] | None
    communicate_scorer: str
    num_trials: int | None
    max_steps: int | None
    task_ids: list[str]
    trials: list[TrialRecord]
    retries: list[RetryEvent] | None  # None = 재시도 로그를 받지 못함 (0회와 구별)
    guard: dict[str, Any] | None = None  # 가드 관련 수 (eval.guard_stats). 내장 에이전트(참고값)는 None
    # False: 배선 확인 실행(측정 결과 아님). 결과표에 쓰지 않고 results/에 저장하지 않는다.
    measurement: bool = True
    gate_set_fingerprint: str | None = None  # 실행 설정 파일의 값 (우리 에이전트만)
    measured_code_sha256: str | None = None  # 실행 설정 파일의 값 (eval/code_hash.py). 이 값이 없던 때의 실행은 None
    seed: int | None = None  # 결과 파일의 info.seed (τ²-bench가 실제로 쓴 값)
    max_replans: int | None = None  # 실행 설정 파일의 값. 내장 에이전트와 이 값이 없던 때의 실행은 None
    max_retries: int | None = None  # 실행 설정 파일의 값 (τ²-bench 시행 재시도 횟수, 측정은 0). 이 값이 없던 때의 실행은 None

    # 비용의 기준과 대조 (call_log.reconcile). 호출 기록이 없던 때의 실행은 None
    call_costs: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["aggregate"] = aggregate(self.trials, self.retries)
        return data


# ---------------------------------------------------------------- 읽기


def load_results(path: Path) -> Results:
    """τ²-bench의 Results.load()로 결과 파일을 읽는다.

    Results.load()는 인코딩을 지정하지 않고 파일을 연다. Windows에서 UTF-8 모드가 꺼져 있으면
    한글·기호가 든 파일을 cp949로 잘못 읽을 수 있으므로, 그런 파일은 UTF-8 모드에서만 읽는다.
    """
    path = Path(path)
    raw = path.read_bytes()
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise RecordError(f"UTF-8 파일이 아니다: {path}") from e
    if not raw.isascii() and not sys.flags.utf8_mode:
        raise RecordError(
            f"{path}에 ASCII 밖의 문자가 있다. PYTHONUTF8=1로 다시 실행한다 "
            "(UTF-8 모드가 꺼져 있으면 Windows에서 잘못 읽힌다)."
        )
    return Results.load(path)


def parse_retry_log(text: str) -> list[RetryEvent]:
    """τ²-bench 실행 로그에서 시행 재시도가 일어난 지점을 뽑는다.

    "Retry n/m for task X" 줄 하나가 실패한 시도 하나(n번째 시도)이고, 그 뒤에 재시도가 이어진다.
    RetryEvent의 attempt는 실패한 시도 번호(n), max_attempts는 최대 시도 수(m + 1)다.
    마지막 시도의 실패는 결과 파일에 infrastructure_error로 남는다 (여기서는 세지 않는다).
    측정 실행은 시행 재시도를 끄므로(--max-retries 0) 이 목록은 비어 있어야 한다.
    """
    events = []
    for line in text.splitlines():
        m = RETRY_LINE.match(line)
        if m:
            events.append(
                RetryEvent(
                    task_id=m["task_id"],
                    attempt=int(m["retry"]),
                    max_attempts=int(m["max"]) + 1,
                    error=m["error"].strip(),
                )
            )
    return events


# ---------------------------------------------------------------- 시행 요약


def _sum_usage(sim: SimulationRun, role: str, max_tokens: int | None = None) -> Usage:
    usage = Usage(capped_calls=None if max_tokens is None else 0)
    for msg in sim.messages:
        if getattr(msg, "role", None) != role:
            continue
        if (getattr(msg, "generation_time_seconds", None) or 0.0) > SLOW_CALL_SECONDS:
            usage.slow_calls += 1
        u = getattr(msg, "usage", None)
        if not u:
            continue
        usage.prompt_tokens += int(u.get("prompt_tokens") or 0)
        usage.completion_tokens += int(u.get("completion_tokens") or 0)
        usage.cost += float(getattr(msg, "cost", None) or 0.0)
        # 우리 에이전트의 메시지는 한 턴의 모델 호출(재계획 포함)을 합산한 값이다. 호출 수와 한 호출의 최대
        # 입력 길이는 raw_data의 호출별 기록으로 센다. 합산값으로 세면 입력 길이를 부풀린다.
        per_call = _per_call_usages(msg)
        for cu in per_call if per_call is not None else [u]:
            usage.calls += 1
            usage.max_prompt_tokens = max(usage.max_prompt_tokens, int((cu or {}).get("prompt_tokens") or 0))
            if max_tokens is not None and int((cu or {}).get("completion_tokens") or 0) >= max_tokens:
                usage.capped_calls += 1
    return usage


def _per_call_usages(msg) -> list | None:
    """우리 에이전트 메시지면 모델 호출별 usage 목록, 아니면 None."""
    raw = getattr(msg, "raw_data", None)
    guard = raw.get("tool_call_guard") if isinstance(raw, dict) else None
    if not isinstance(guard, dict) or "model_calls" not in guard:
        return None
    return [c.get("usage") for c in guard["model_calls"]]


def message_calls(results: Results) -> list[tuple[str, int, int]]:
    """결과 파일의 메시지에 남은 모델 호출: (역할, 입력 토큰, 출력 토큰). 재계획 전에 막힌 호출도 들어간다."""
    calls = []
    for sim in results.simulations:
        for msg in sim.messages:
            role = {"assistant": call_log.AGENT, "user": call_log.USER}.get(getattr(msg, "role", None))
            u = getattr(msg, "usage", None)
            if role is None or not u:
                continue
            per_call = _per_call_usages(msg)
            for cu in per_call if per_call is not None else [u]:
                cu = cu or {}
                calls.append((role, int(cu.get("prompt_tokens") or 0), int(cu.get("completion_tokens") or 0)))
    return calls


def _call_costs(results: Results, trials: list[TrialRecord], records: list[dict]) -> dict[str, Any]:
    tau2 = [c for t in trials for c in (t.tau2_agent_cost, t.tau2_user_cost) if c is not None]
    return call_log.reconcile(
        records,
        message_calls(results),
        message_cost=sum(t.agent.cost + t.user.cost for t in trials),
        tau2_cost=sum(tau2) if tau2 else None,
        n_infra_trials=sum(t.termination_reason == INFRA_ERROR for t in trials),
    )


def _num_ctx(llm_args: dict[str, Any] | None) -> int | None:
    if not llm_args:
        return None
    value = llm_args.get("num_ctx")
    return int(value) if value else None


def _max_tokens(llm_args: dict[str, Any] | None) -> int | None:
    value = (llm_args or {}).get("max_tokens")
    return int(value) if value else None


def _near_limit(usage: Usage, num_ctx: int | None) -> bool:
    return num_ctx is not None and usage.max_prompt_tokens >= NEAR_CONTEXT_RATIO * num_ctx


def trial_record(
    sim: SimulationRun,
    *,
    agent_num_ctx: int | None = None,
    user_num_ctx: int | None = None,
    agent_max_tokens: int | None = None,
    user_max_tokens: int | None = None,
) -> TrialRecord:
    notes: list[str] = []
    info = sim.reward_info
    breakdown = info.reward_breakdown if info is not None else None
    scored = breakdown is not None

    if scored:
        reward = float(info.reward)
        db = breakdown.get(RewardType.DB)
        communicate = breakdown.get(RewardType.COMMUNICATE)
        if db is None:
            notes.append("reward_breakdown에 DB가 없다")
        if communicate is None:
            notes.append("reward_breakdown에 COMMUNICATE가 없다")
        db = float(db) if db is not None else None
        communicate = float(communicate) if communicate is not None else None
    else:
        reward = db = communicate = None

    agent = _sum_usage(sim, "assistant", agent_max_tokens)
    user = _sum_usage(sim, "user", user_max_tokens)
    sim_info = sim.info or {}
    termination = str(getattr(sim.termination_reason, "value", sim.termination_reason))
    failure_class = (
        classify_failure(sim_info.get("error_type"), sim_info.get("error"), sim_info.get("error_traceback"))
        if termination == INFRA_ERROR
        else None
    )

    return TrialRecord(
        task_id=str(sim.task_id),
        trial=sim.trial,
        seed=sim.seed,
        termination_reason=termination,
        scored=scored,
        reward=reward,
        db=db,
        communicate=communicate,
        agent=agent,
        user=user,
        tau2_agent_cost=sim.agent_cost,
        tau2_user_cost=sim.user_cost,
        # 컨텍스트 초과로 끝난 시행은 메시지가 남지 않아 토큰으로는 알 수 없다. 분류로 센다.
        near_context_limit=(
            _near_limit(agent, agent_num_ctx) or _near_limit(user, user_num_ctx) or failure_class in CONTEXT_EXCEEDED
        ),
        n_messages=len(sim.messages),
        duration_s=float(sim.duration or 0.0),
        error_type=sim_info.get("error_type"),
        error=sim_info.get("error"),
        failure_class=failure_class,
        notes=notes,
    )


# ---------------------------------------------------------------- 실행 요약


def _our_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def check_final_test(
    *, run_name: str, condition: str, run_settings: dict, sim_ids: list[str], task_ids: list[str], split: Split | None = None
) -> None:
    """최종 측정의 기록인가: 실행 설정이 동결 값과 같고, 분할과 과제가 시험 집합 20개인가."""
    problems = frozen.problems(run_settings, condition)
    if not frozen.is_run_name(run_name, condition):
        problems.append(f"실행 이름이 d<두 자리 일>_{condition}_test 꼴이 아니다: {run_name}")
    if run_settings.get("run_name") != run_name:
        problems.append(f"실행 이름이 실행 설정 파일과 다르다: {run_name}, {run_settings.get('run_name')}")
    if run_settings.get("task_split_name") != TEST:
        problems.append(f"실행 설정의 분할이 {TEST}가 아니다: {run_settings.get('task_split_name')}")
    if run_settings.get("our_commit_dirty") is not False:
        problems.append("커밋하지 않은 변경이 있는 코드로 돌린 실행이다")
    expected = set(test_task_ids(split))
    for where, ids in (("실행 설정", run_settings.get("task_ids") or []), ("시뮬레이션", sim_ids), ("결과 파일의 과제 정의", task_ids)):
        if {str(i) for i in ids} != expected:
            problems.append(f"{where}의 과제가 시험 집합 {len(expected)}개와 다르다")
    if problems:
        raise RecordError("최종 측정의 기록으로 받을 수 없다:\n" + "\n".join(f"- {p}" for p in problems))


def summarize_results(
    results: Results,
    *,
    run_name: str,
    condition: str,
    source_path: Path,
    retry_log: str | None = None,
    split: Split | None = None,
    decisions: list | None = None,
    run_settings: dict | None = None,
    allow_wiring: bool = False,
    calls: list[dict] | None = None,
    final_test: bool = False,
) -> RunSummary:
    """calls: 호출 기록(call_log.read). 실행 설정 파일에 call_log가 있는 실행에는 반드시 준다.

    decisions: 판정 기록(DecisionRecord 목록). 우리 에이전트의 조건(A-E)에는 반드시 준다.

    run_settings: 실행 설정 파일(run_settings.json)의 내용. 모든 실행에 반드시 준다 (eval.run_tau2가 만든다).
    allow_wiring: 배선 확인 실행을 요약한다. 그 요약은 measurement=False가 된다.
    final_test: 시험 집합 최종 측정의 기록을 요약한다. 개발 집합 기록은 거부한다.
    """
    if condition not in CONDITIONS:
        raise RecordError(f"알 수 없는 조건: {condition} (가능: {', '.join(CONDITIONS)})")
    if condition in GUARDED_CONDITIONS and decisions is None:
        raise RecordError(f"조건 {condition}에는 판정 기록이 필요하다")
    if condition not in GUARDED_CONDITIONS and decisions is not None:
        raise RecordError(f"조건 {condition}(내장 에이전트)에는 판정 기록이 없어야 한다")

    measurement = check_run_identity(
        results, condition=condition, decisions=decisions, run_settings=run_settings, allow_wiring=allow_wiring
    )

    if (run_settings or {}).get("call_log") and calls is None:
        raise RecordError("호출 기록(calls.jsonl)이 없다. 실행 설정 파일에는 기록했다고 되어 있다.")

    run_info = results.info
    scorer = run_info.communicate_scoring.scorer if run_info.communicate_scoring else None
    if scorer != CommunicateScorer.SUBSTRING:
        raise RecordError(f"채점기가 substring이 아니다: {scorer}. 규칙 6에 따라 요약하지 않는다.")

    # 시뮬레이션과 파일에 담긴 과제 정의 양쪽 모두 개발 집합인지 (최종 측정이면 시험 집합 20개인지) 확인한다.
    sim_ids = [str(sim.task_id) for sim in results.simulations]
    task_ids = [str(task.id) for task in results.tasks]
    if final_test:
        check_final_test(
            run_name=run_name, condition=condition, run_settings=run_settings, sim_ids=sim_ids, task_ids=task_ids, split=split
        )
    else:
        assert_dev_only(sim_ids + task_ids, split)

    agent_info = run_info.agent_info
    user_info = run_info.user_info
    agent_args = getattr(agent_info, "llm_args", None)
    user_args = getattr(user_info, "llm_args", None)
    agent_ctx, user_ctx = _num_ctx(agent_args), _num_ctx(user_args)

    source_path = Path(source_path)
    try:
        source_label = source_path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        source_label = source_path.name

    trials = [
        trial_record(
            sim, agent_num_ctx=agent_ctx, user_num_ctx=user_ctx,
            agent_max_tokens=_max_tokens(agent_args), user_max_tokens=_max_tokens(user_args),
        )
        for sim in results.simulations
    ]
    return RunSummary(
        run_name=run_name,
        condition=condition,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source_file=source_label,
        source_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
        tau2_commit=resolve_tau2_commit(results, run_settings),
        our_commit=_our_commit(),
        agent_llm=getattr(agent_info, "llm", None),
        agent_llm_args=agent_args,
        user_llm=getattr(user_info, "llm", None),
        user_llm_args=user_args,
        communicate_scorer=scorer.value,
        num_trials=run_info.num_trials,
        max_steps=run_info.max_steps,
        task_ids=sorted(set(task_ids), key=task_ids.index),
        trials=trials,
        call_costs=_call_costs(results, trials, calls) if calls is not None else None,
        retries=parse_retry_log(retry_log) if retry_log is not None else None,
        guard=_guard(results, decisions, condition, run_settings) if decisions is not None else None,
        measurement=measurement,
        gate_set_fingerprint=run_settings.get("gate_set_fingerprint") if run_settings else None,
        measured_code_sha256=run_settings.get("measured_code_sha256") if run_settings else None,
        seed=run_info.seed,
        max_replans=run_settings.get("max_replans") if run_settings else None,
        max_retries=run_settings.get("max_retries") if run_settings else None,
    )


def resolve_tau2_commit(results: Results, run_settings: dict | None) -> str | None:
    """요약에 적을 τ²-bench 커밋.

    결과 파일의 info.git_commit은 실행한 폴더의 커밋이라 믿지 않는다 (eval/tau2_version.py).
    실행 설정 파일의 tau2_commit(실행 스크립트가 external/tau2-bench에서 읽은 값)을 쓰고,
    고정 커밋과 다르면 요약하지 않는다. 모든 실행에 실행 설정 파일이 있다 (check_run_identity가 먼저 확인).
    """
    from eval.tau2_version import TAU2_COMMIT

    commit = (run_settings or {}).get("tau2_commit")
    if commit != TAU2_COMMIT:
        raise RecordError(f"실행 설정 파일의 τ²-bench 커밋이 고정 커밋이 아니다: {commit} (고정: {TAU2_COMMIT})")
    return commit


def measurement_gate_ids() -> set[str]:
    from tool_call_guard.airline.gates import ALL_GATES

    return {g.gate_id for g in ALL_GATES}


def check_run_identity(
    results: Results,
    *,
    condition: str,
    decisions: list | None,
    run_settings: dict | None,
    allow_wiring: bool = False,
) -> bool:
    """이 결과를 요약해도 되는지 확인하고, 측정 결과인지(True) 배선 확인인지(False) 돌려준다.

    모든 실행은 실행 설정 파일이 있어야 한다 (내장 에이전트도 eval.run_tau2 --builtin-agent로 실행한다).
    에이전트는 결과 파일의 에이전트 이름으로 구분하고, 실행 설정 파일의 에이전트·조건과 맞아야 한다.
    배선 확인 실행(wiring_check)은 어느 에이전트든 측정으로 요약하지 않는다.
    - 내장 에이전트(llm_agent): 조건은 tau2_llm_agent. 판정 기록이 없다.
    - 우리 에이전트(tcg_langgraph): 배선 확인 실행을 두 겹으로 막는다.
      1겹: 실행 설정 파일의 wiring_check, 또는 게이트 목록에 wiring_ 게이트가 있으면 거부.
      2겹: 판정 기록의 게이트가 측정용 목록(ALL_GATES)에 없으면 거부.
      그리고 판정 기록의 gate_set_fingerprint가 모두 같고 실행 설정 파일의 값과 같아야 한다 (배선 확인도).
    """
    from eval.wiring_gates import WIRING_PREFIX

    agent = getattr(results.info.agent_info, "implementation", None)
    if agent == BUILTIN_AGENT:
        if condition in GUARDED_CONDITIONS:
            raise RecordError(f"내장 에이전트({agent}) 결과를 조건 {condition}으로 요약할 수 없다 (조건 tau2_llm_agent)")
        if decisions is not None:
            raise RecordError("내장 에이전트 결과에는 판정 기록이 없어야 한다")
    elif agent == OUR_AGENT:
        if condition not in GUARDED_CONDITIONS:
            raise RecordError(f"우리 에이전트({agent}) 결과를 조건 {condition}으로 요약할 수 없다")
    else:
        raise RecordError(f"알 수 없는 에이전트: {agent} (가능: {OUR_AGENT}, {BUILTIN_AGENT})")

    if run_settings is None:
        raise RecordError(
            f"실행 설정 파일(run_settings.json)이 필요하다 ({agent}). eval.run_tau2로 실행한 결과만 요약한다."
        )
    for key, expected in (("agent", agent), ("condition", condition)):
        if run_settings.get(key) != expected:
            raise RecordError(f"실행 설정 파일의 {key}가 맞지 않는다: {run_settings.get(key)!r} (기대: {expected!r})")

    # 1겹: 실행 설정 파일
    wiring_listed = [g for g in run_settings.get("gates", []) if g.startswith(WIRING_PREFIX)]
    is_wiring = bool(run_settings.get("wiring_check")) or bool(wiring_listed)
    if is_wiring and not allow_wiring:
        raise RecordError(
            f"배선 확인 실행이다 (wiring_check={run_settings.get('wiring_check')}, 게이트 {wiring_listed}). "
            "측정 결과로 요약하지 않는다. 확인용으로 보려면 --wiring-check를 준다."
        )

    if agent == BUILTIN_AGENT:
        return not is_wiring

    # 2겹: 판정 기록
    decisions = decisions or []
    used = {gr["gate_id"] for r in decisions for gr in r.gate_results}
    foreign = sorted(used - measurement_gate_ids())
    if foreign and not allow_wiring:
        raise RecordError(f"판정 기록에 측정용 목록(ALL_GATES)에 없는 게이트가 있다: {foreign}. 측정 결과로 요약하지 않는다.")
    fingerprints = sorted({r.gate_set_fingerprint for r in decisions})
    if len(fingerprints) > 1:
        raise RecordError(f"판정 기록의 게이트 묶음 지문이 여러 개다: {fingerprints}")
    if fingerprints and fingerprints[0] != run_settings.get("gate_set_fingerprint"):
        raise RecordError(
            f"판정 기록의 게이트 묶음 지문({fingerprints[0]})이 실행 설정 파일의 값"
            f"({run_settings.get('gate_set_fingerprint')})과 다르다"
        )
    return not (is_wiring or foreign)


def _guard(results: Results, decisions: list, condition: str, run_settings: dict | None) -> dict[str, Any]:
    from eval.guard_stats import GuardStatsError, guard_stats

    try:
        stats = guard_stats(results, decisions, condition=condition)
    except GuardStatsError as e:
        raise RecordError(f"판정 기록 집계 실패: {e}") from e
    if run_settings is not None and stats["run_name"] is not None and stats["run_name"] != run_settings.get("run_name"):
        raise RecordError(f"결과 파일의 실행 이름({stats['run_name']})이 실행 설정 파일({run_settings.get('run_name')})과 다르다")
    return stats


# ---------------------------------------------------------------- 집계


def aggregate(trials: list[TrialRecord], retries: list[RetryEvent] | None = None) -> dict[str, Any]:
    """조건 하나의 시행들을 집계한다. 분모는 전체 시행 수이고, 채점 안 된 시행은 실패로 센다."""
    n = len(trials)
    passed = sum(t.passed for t in trials)
    db_passed = sum(t.db_passed for t in trials)
    termination: dict[str, int] = {}
    for t in trials:
        termination[t.termination_reason] = termination.get(t.termination_reason, 0) + 1
    agent, user = Usage(), Usage()
    for t in trials:
        agent.add(t.agent)
        user.add(t.user)
    return {
        "n_trials": n,
        "n_scored": sum(t.scored for t in trials),
        "n_not_scored": sum(not t.scored for t in trials),
        "n_passed": passed,
        "pass_rate": passed / n if n else None,
        "n_db_passed": db_passed,
        "db_pass_rate": db_passed / n if n else None,
        "termination_counts": dict(sorted(termination.items())),
        "n_near_context_limit": sum(t.near_context_limit for t in trials),
        "agent_usage": asdict(agent),
        "user_usage": asdict(user),
        "total_cost": agent.cost + user.cost,
        "n_retries": len(retries) if retries is not None else None,
        "infra_failure_classes": {
            c: n for c in ALL_FAILURE_CLASSES if (n := sum(t.failure_class == c for t in trials))
        },
    }
