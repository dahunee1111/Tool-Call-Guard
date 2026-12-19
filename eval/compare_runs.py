"""여러 실행을 한 표로 비교해도 되는지 검사한다.

조건 간 비교는 아래 값이 모두 같은 실행끼리만 한다 (docs/design.md 측정 절).
- measured_code_sha256: 측정에 쓰인 코드 (eval/code_hash.py). 게이트뿐 아니라 에이전트 루프가 바뀌어도 달라진다.
- gate_set_fingerprint: 게이트 묶음 (조건 A도 기록 모드로 같은 게이트를 돌린다)
- tau2_commit
- 모델 설정: agent_llm, agent_llm_args, user_llm, user_llm_args

값이 없는 실행도 거부한다 (None끼리 같다고 보지 않는다). 그래서 게이트가 없는 내장 에이전트(참고값)는
조건 표에 들어가지 않는다. 결과표 코드는 아직 없다. 결과표를 만들 때 이 검사를 먼저 부른다.
"""

from __future__ import annotations

from typing import Any, Mapping

COMPARABLE_KEYS = (
    "measured_code_sha256",
    "gate_set_fingerprint",
    "tau2_commit",
    "agent_llm",
    "agent_llm_args",
    "user_llm",
    "user_llm_args",
)


class IncomparableRunsError(Exception):
    """한 표로 비교할 수 없는 실행들이다."""


def _show(value: Any) -> str:
    return "(없음)" if value is None else repr(value)


def check_comparable(runs: Mapping[str, Mapping[str, Any]]) -> None:
    """runs: 실행 이름 -> 요약(RunSummary.to_dict() 또는 저장된 요약 JSON). 비교할 수 없으면 IncomparableRunsError."""
    if not runs:
        raise IncomparableRunsError("비교할 실행이 없다")
    problems = []
    for key in COMPARABLE_KEYS:
        missing = [name for name, run in runs.items() if run.get(key) is None]
        if missing:
            problems.append(f"{key}: 값이 없는 실행: {', '.join(missing)}")
            continue
        groups: list[tuple[Any, list[str]]] = []
        for name, run in runs.items():
            for value, names in groups:
                if value == run[key]:
                    names.append(name)
                    break
            else:
                groups.append((run[key], [name]))
        if len(groups) > 1:
            problems.append(f"{key}가 다르다: " + "; ".join(f"{', '.join(n)} = {_show(v)}" for v, n in groups))
    if problems:
        raise IncomparableRunsError("한 표로 비교할 수 없는 실행이다:\n" + "\n".join(f"- {p}" for p in problems))
