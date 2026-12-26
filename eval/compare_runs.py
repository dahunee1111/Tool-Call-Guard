"""여러 실행을 한 표로 비교해도 되는지 검사한다.

두 가지 검사가 있다.

check_comparable (조건 간 비교, 조건 A-E): 아래 값이 모두 같은 실행끼리만 비교한다 (docs/design.md 측정 절).
- measured_code_sha256: 측정에 쓰인 코드 (eval/code_hash.py). 게이트뿐 아니라 에이전트 루프가 바뀌어도 달라진다.
- gate_set_fingerprint: 게이트 묶음 (조건 A도 기록 모드로 같은 게이트를 돌린다)
- tau2_commit
- 모델 설정: agent_llm, agent_llm_args, user_llm, user_llm_args
- 실행 설정: max_steps, max_replans, max_retries(시행 재시도), seed, num_trials, task_ids (과제 목록, 순서 무시)

check_reference_comparable (내장 에이전트 참고값과 조건 A): 느슨한 검사.
내장 에이전트는 우리 코드와 게이트를 쓰지 않으므로 measured_code_sha256, gate_set_fingerprint, max_replans를
보지 않는다. 나머지(tau2_commit, 모델 설정, max_steps, max_retries, seed, num_trials, task_ids)는 같아야 한다.
조건이 tau2_llm_agent와 A가 아닌 실행은 받지 않는다 (C-E를 느슨한 검사로 비교하지 못하게).

두 검사 모두 과제가 한 분할(개발 집합 또는 시험 집합)에만 속하는지도 본다 (one_split).

값이 없는 실행도 거부한다 (None끼리 같다고 보지 않는다). 그래서 게이트가 없는 내장 에이전트(참고값)는
조건 표(check_comparable)에 들어가지 않는다. 결과표 코드(eval/results_table.py)가 표를 만들기 전에 이 검사를 부른다.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from eval.splits import SplitError, split_of

MODEL_KEYS = ("agent_llm", "agent_llm_args", "user_llm", "user_llm_args")

COMPARABLE_KEYS = (
    "measured_code_sha256",
    "gate_set_fingerprint",
    "tau2_commit",
    *MODEL_KEYS,
    "max_steps",
    "max_replans",
    "max_retries",
    "seed",
    "num_trials",
    "task_ids",
)

REFERENCE_KEYS = ("tau2_commit", *MODEL_KEYS, "max_steps", "max_retries", "seed", "num_trials", "task_ids")
REFERENCE_CONDITIONS = frozenset({"tau2_llm_agent", "A"})

# 비교 전에 값을 바꾸는 항목. 과제 목록은 순서를 무시한다.
NORMALIZE: dict[str, Callable[[Any], Any]] = {"task_ids": lambda ids: sorted(str(i) for i in ids)}


class IncomparableRunsError(Exception):
    """한 표로 비교할 수 없는 실행들이다."""


def _show(value: Any) -> str:
    return "(없음)" if value is None else repr(value)


def _check(runs: Mapping[str, Mapping[str, Any]], keys: tuple[str, ...], title: str) -> None:
    if not runs:
        raise IncomparableRunsError("비교할 실행이 없다")
    problems = []
    for key in keys:
        missing = [name for name, run in runs.items() if run.get(key) is None]
        if missing:
            problems.append(f"{key}: 값이 없는 실행: {', '.join(missing)}")
            continue
        normalize = NORMALIZE.get(key, lambda v: v)
        groups: list[tuple[Any, list[str]]] = []
        for name, run in runs.items():
            value = normalize(run[key])
            for seen, names in groups:
                if seen == value:
                    names.append(name)
                    break
            else:
                groups.append((value, [name]))
        if len(groups) > 1:
            problems.append(f"{key}가 다르다: " + "; ".join(f"{', '.join(n)} = {_show(v)}" for v, n in groups))
    if problems:
        raise IncomparableRunsError(f"{title}:\n" + "\n".join(f"- {p}" for p in problems))


def one_split(runs: Mapping[str, Mapping[str, Any]]) -> str:
    """모든 실행의 과제가 속한 분할 이름. 개발 집합과 시험 집합이 섞였으면 IncomparableRunsError."""
    try:
        return split_of(i for run in runs.values() for i in run["task_ids"])
    except SplitError as e:
        raise IncomparableRunsError(f"한 표로 비교할 수 없는 실행이다: {e}") from e


def check_comparable(runs: Mapping[str, Mapping[str, Any]]) -> None:
    """조건 간 비교. runs: 실행 이름 -> 요약(RunSummary.to_dict() 또는 저장된 요약 JSON).

    비교할 수 없으면 IncomparableRunsError.
    """
    _check(runs, COMPARABLE_KEYS, "한 표로 비교할 수 없는 실행이다")
    one_split(runs)


def check_reference_comparable(runs: Mapping[str, Mapping[str, Any]]) -> None:
    """내장 에이전트 참고값(tau2_llm_agent)과 조건 A의 비교. 느슨한 검사 (모듈 설명 참고)."""
    others = [f"{name}({run.get('condition')})" for name, run in runs.items() if run.get("condition") not in REFERENCE_CONDITIONS]
    if others:
        raise IncomparableRunsError(
            "참고값 비교는 내장 에이전트(tau2_llm_agent)와 조건 A만 받는다. 다른 조건은 check_comparable로 비교한다: "
            + ", ".join(others)
        )
    _check(runs, REFERENCE_KEYS, "참고값과 비교할 수 없는 실행이다")
    one_split(runs)
