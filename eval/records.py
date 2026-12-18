"""τ²-bench 결과 파일(results.json)을 시행별 기록으로 요약하고 집계한다.

규칙 (CLAUDE.md 절대 규칙 3, 6, 8, 9 / docs/design.md 측정 절):
- 시행마다 최종 점수, DB 점수, 소통 점수를 따로 저장한다.
- 중간에 멈춰 `reward_breakdown`이 비어 있는 시행은 0을 채우지 않고 "채점 안 됨"(None)으로 둔다.
  집계에서는 최종 점수와 DB 점수 모두 실패로 센다.
- 토큰과 비용은 메시지별 `usage`와 `cost`를 합산한다. τ²-bench가 시행 단위로 기록한 값은
  대조용으로 따로 남긴다.
- 개발 집합 기록만 다룬다. 시험 집합 과제가 섞여 있으면 아무것도 저장하지 않고 예외를 던진다.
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

from eval.splits import REPO_ROOT, Split, assert_dev_only

# 집계에서 받아들이는 조건 이름. tau2_llm_agent는 τ²-bench 내장 에이전트(참고값)다.
CONDITIONS = ("A", "B", "C", "D", "E", "tau2_llm_agent")
GUARDED_CONDITIONS = ("A", "B", "C", "D", "E")  # 우리 에이전트(LangGraph 루프)로 돈 조건
NEAR_CONTEXT_RATIO = 0.95
PASS_THRESHOLD = 1.0 - 1e-6

# τ²-bench runner/progress.py가 재시도 직전에 남기는 WARNING 로그 문장.
RETRY_LINE = re.compile(r"Task (?P<task_id>\S+) failed \(attempt (?P<attempt>\d+)/(?P<max>\d+)\): (?P<error>.*)")


class RecordError(Exception):
    """결과 파일을 요약할 수 없다 (규칙 위반 또는 형식 문제)."""


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    max_prompt_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost += other.cost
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
    """τ²-bench 실행 로그에서 재시도가 일어난 지점을 뽑는다.

    "failed (attempt n/m)" 줄 하나가 실패한 시도 하나이고, 그 뒤에 재시도가 이어진다.
    마지막 시도의 실패는 "failed after m attempts"로 찍히며 결과 파일에 infrastructure_error로 남는다.
    """
    events = []
    for line in text.splitlines():
        m = RETRY_LINE.search(line)
        if m:
            events.append(
                RetryEvent(
                    task_id=m["task_id"],
                    attempt=int(m["attempt"]),
                    max_attempts=int(m["max"]),
                    error=m["error"].strip(),
                )
            )
    return events


# ---------------------------------------------------------------- 시행 요약


def _sum_usage(sim: SimulationRun, role: str) -> Usage:
    usage = Usage()
    for msg in sim.messages:
        if getattr(msg, "role", None) != role:
            continue
        u = getattr(msg, "usage", None)
        if not u:
            continue
        prompt = int(u.get("prompt_tokens") or 0)
        usage.calls += 1
        usage.prompt_tokens += prompt
        usage.completion_tokens += int(u.get("completion_tokens") or 0)
        usage.cost += float(getattr(msg, "cost", None) or 0.0)
        usage.max_prompt_tokens = max(usage.max_prompt_tokens, prompt)
    return usage


def _num_ctx(llm_args: dict[str, Any] | None) -> int | None:
    if not llm_args:
        return None
    value = llm_args.get("num_ctx")
    return int(value) if value else None


def _near_limit(usage: Usage, num_ctx: int | None) -> bool:
    return num_ctx is not None and usage.max_prompt_tokens >= NEAR_CONTEXT_RATIO * num_ctx


def trial_record(
    sim: SimulationRun,
    *,
    agent_num_ctx: int | None = None,
    user_num_ctx: int | None = None,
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

    agent = _sum_usage(sim, "assistant")
    user = _sum_usage(sim, "user")
    sim_info = sim.info or {}

    return TrialRecord(
        task_id=str(sim.task_id),
        trial=sim.trial,
        seed=sim.seed,
        termination_reason=str(getattr(sim.termination_reason, "value", sim.termination_reason)),
        scored=scored,
        reward=reward,
        db=db,
        communicate=communicate,
        agent=agent,
        user=user,
        tau2_agent_cost=sim.agent_cost,
        tau2_user_cost=sim.user_cost,
        near_context_limit=_near_limit(agent, agent_num_ctx) or _near_limit(user, user_num_ctx),
        n_messages=len(sim.messages),
        duration_s=float(sim.duration or 0.0),
        error_type=sim_info.get("error_type"),
        error=sim_info.get("error"),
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


def summarize_results(
    results: Results,
    *,
    run_name: str,
    condition: str,
    source_path: Path,
    retry_log: str | None = None,
    split: Split | None = None,
    decisions: list | None = None,
) -> RunSummary:
    """decisions: 판정 기록(DecisionRecord 목록). 우리 에이전트의 조건(A-E)에는 반드시 준다."""
    if condition not in CONDITIONS:
        raise RecordError(f"알 수 없는 조건: {condition} (가능: {', '.join(CONDITIONS)})")
    if condition in GUARDED_CONDITIONS and decisions is None:
        raise RecordError(f"조건 {condition}에는 판정 기록이 필요하다")
    if condition not in GUARDED_CONDITIONS and decisions is not None:
        raise RecordError(f"조건 {condition}(내장 에이전트)에는 판정 기록이 없어야 한다")

    run_info = results.info
    scorer = run_info.communicate_scoring.scorer if run_info.communicate_scoring else None
    if scorer != CommunicateScorer.SUBSTRING:
        raise RecordError(f"채점기가 substring이 아니다: {scorer}. 규칙 6에 따라 요약하지 않는다.")

    # 시뮬레이션과 파일에 담긴 과제 정의 양쪽 모두 개발 집합인지 확인한다.
    sim_ids = [str(sim.task_id) for sim in results.simulations]
    task_ids = [str(task.id) for task in results.tasks]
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

    return RunSummary(
        run_name=run_name,
        condition=condition,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source_file=source_label,
        source_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
        tau2_commit=run_info.git_commit,
        our_commit=_our_commit(),
        agent_llm=getattr(agent_info, "llm", None),
        agent_llm_args=agent_args,
        user_llm=getattr(user_info, "llm", None),
        user_llm_args=user_args,
        communicate_scorer=scorer.value,
        num_trials=run_info.num_trials,
        max_steps=run_info.max_steps,
        task_ids=sorted(set(task_ids), key=task_ids.index),
        trials=[trial_record(sim, agent_num_ctx=agent_ctx, user_num_ctx=user_ctx) for sim in results.simulations],
        retries=parse_retry_log(retry_log) if retry_log is not None else None,
        guard=_guard(results, decisions, condition) if decisions is not None else None,
    )


def _guard(results: Results, decisions: list, condition: str) -> dict[str, Any]:
    from eval.guard_stats import GuardStatsError, guard_stats

    try:
        return guard_stats(results, decisions, condition=condition)
    except GuardStatsError as e:
        raise RecordError(f"판정 기록 집계 실패: {e}") from e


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
    }
