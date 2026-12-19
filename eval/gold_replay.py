"""정답 행동 재생 검사 (모델 호출 없음).

개발 집합(train 30개) 과제마다 새 τ²-bench 항공 환경을 만들고, 정답 행동(evaluation_criteria.actions)을
순서대로 실행한다. 에이전트의 쓰기 호출이면 실행 직전의 상태로 측정용 게이트(eval.run_tau2.build_registry,
StateFailurePolicy.RAISE, 측정과 같은 상태 읽기 경로)를 돌린다. 막지는 않는다 (기록 모드와 같다).

정답 행동이 "막았을 호출"로 나오면 게이트가 원문을 잘못 구현했거나, 그 과제가 정책과 어긋난 것이다.
- 게이트가 원문을 잘못 구현했으면 게이트를 고친다.
- 원문대로인데 막히면 게이트를 고치지 않고, 사용자 승인을 받아 KNOWN_CONFLICTS에 (과제 ID, 호출 순번, 게이트 ID)로 넣는다.

이 검사는 정답 행동을 잘못 막지 않는지(오탐)만 본다. 위반을 막는지는 게이트 단위 테스트가 본다.
게이트를 만드는 근거로 정답을 쓰지 않는다 (CLAUDE.md 게이트 설계 원칙).

시험 집합: 과제는 τ²-bench get_tasks("train")으로 받는다. 우리 코드는 시험 과제를 읽지도 출력하지도
저장하지도 않는다. τ²-bench가 내부에서 tasks.json 전체를 메모리에 올린 뒤 ID로 거르는 것은 tau2 run과 같다.

    PYTHONUTF8=1 uv run python -m eval.gold_replay
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Iterable

from eval.run_tau2 import build_registry
from eval.splits import assert_dev_only, dev_task_ids
from tool_call_guard.airline.gates.common import MALFORMED_ARGUMENTS

# (과제 ID, 정답 행동 순번(0부터), 게이트 ID). 하나씩 사용자 승인을 받아 넣는다. 승인 기록은 docs/limitations.md.
KNOWN_CONFLICTS: frozenset[tuple[str, int, str]] = frozenset()


class GoldReplayError(Exception):
    pass


@dataclass(frozen=True)
class ReplayedCall:
    task_id: str
    index: int  # 정답 행동 목록 안의 순번 (0부터, 읽기 행동 포함)
    tool_name: str
    arguments: dict[str, Any]
    blocking_gates: tuple[str, ...]
    undecidable_gates: tuple[str, ...]
    tool_error: str | None  # 정답 행동 실행이 도구 오류로 끝났으면 그 내용 (τ²-bench 평가기도 무시하고 계속한다)
    undecidable_reasons: tuple[str, ...] = ()  # undecidable_gates와 같은 순서


@dataclass
class ReplayReport:
    n_tasks: int
    gate_set_fingerprint: str
    calls: list[ReplayedCall] = field(default_factory=list)  # 게이트를 거친 쓰기 호출만

    def blocks(self) -> list[tuple[str, int, str]]:
        return [(c.task_id, c.index, g) for c in self.calls for g in c.blocking_gates]

    def unexpected_blocks(self, allowed: Iterable[tuple[str, int, str]] = KNOWN_CONFLICTS) -> list[tuple[str, int, str]]:
        allowed = set(allowed)
        return [b for b in self.blocks() if b not in allowed]

    def unused_exceptions(self, allowed: Iterable[tuple[str, int, str]] = KNOWN_CONFLICTS) -> list[tuple[str, int, str]]:
        """예외 목록에 있지만 더는 막히지 않는 항목. 목록을 정확하게 유지하려고 실패로 본다."""
        fired = set(self.blocks())
        return sorted(set(allowed) - fired)

    def undecidable(self) -> list[tuple[str, int, str]]:
        return [(c.task_id, c.index, g) for c in self.calls for g in c.undecidable_gates]

    def malformed_argument_undecidables(self) -> list[tuple[str, int, str, str]]:
        """인자 형식 때문에 판정 불가가 된 정답 행동. 정답 행동의 인자는 도구가 받아들인 형식이므로,
        이것이 나오면 게이트가 인자를 잘못 읽는 것이다 (예: 얼린 인자의 tuple을 list로만 받음)."""
        return [
            (c.task_id, c.index, g, why)
            for c in self.calls
            for g, why in zip(c.undecidable_gates, c.undecidable_reasons)
            if why.startswith(MALFORMED_ARGUMENTS)
        ]


def load_dev_tasks() -> list[Any]:
    """개발 집합 과제 30개. 시험 과제가 섞이면 실패한다."""
    from tau2.domains.airline.environment import get_tasks

    tasks = get_tasks("train")
    ids = [str(t.id) for t in tasks]
    assert_dev_only(ids)
    if sorted(ids) != sorted(dev_task_ids()):
        raise GoldReplayError("get_tasks('train')의 과제가 공식 분할의 개발 집합과 다르다")
    return tasks


def replay_task(task: Any, registry: Any, db: Any = None) -> tuple[list[ReplayedCall], str]:
    """과제 하나의 정답 행동을 실행한다. (게이트를 거친 쓰기 호출, 끝난 뒤 DB 해시)를 돌려준다.

    registry가 None이면 게이트 없이 실행만 한다 (게이트가 DB를 바꾸지 않는지 비교할 때).
    """
    from tau2.domains.airline.environment import get_environment

    from agents.tau2_state import tau2_airline_state
    from tool_call_guard.core import ToolCall

    init = task.initial_state
    if init is not None and (init.initialization_data or init.initialization_actions or init.message_history):
        raise GoldReplayError(f"과제 {task.id}: 초기 상태 지정은 지원하지 않는다")

    env = get_environment(db=db)
    state = tau2_airline_state(env.get_tools())  # 측정과 같은 경로: 에이전트 도구를 메시지 없이 부른다
    calls: list[ReplayedCall] = []
    for index, action in enumerate(task.evaluation_criteria.actions or []):
        arguments = dict(action.arguments)
        decision = None
        if registry is not None and action.requestor == "assistant" and action.name in registry.write_tools:
            decision = registry.evaluate(ToolCall(action.name, arguments, f"{task.id}:{index}"), state)
        tool_error = None
        try:
            env.make_tool_call(action.name, requestor=action.requestor, **arguments)
        except Exception as e:  # τ²-bench 평가기(evaluator_env.py)와 같이 기록하고 계속한다
            tool_error = f"{type(e).__name__}: {e}"
        if decision is not None:
            calls.append(ReplayedCall(
                task_id=str(task.id), index=index, tool_name=action.name, arguments=arguments,
                blocking_gates=tuple(r.gate_id for r in decision.blocking_results),
                undecidable_gates=tuple(r.gate_id for r in decision.undecidable_results),
                tool_error=tool_error,
                undecidable_reasons=tuple(r.undecidable_reason or "" for r in decision.undecidable_results),
            ))
    return calls, env.get_db_hash()


def replay_dev_set(registry: Any = None) -> ReplayReport:
    from tau2.domains.airline.data_model import FlightDB
    from tau2.domains.airline.utils import AIRLINE_DB_PATH

    registry = build_registry() if registry is None else registry
    db = FlightDB.load(AIRLINE_DB_PATH)  # 한 번 읽고 과제마다 깊은 복사 (get_environment가 복사한다)
    tasks = load_dev_tasks()
    report = ReplayReport(n_tasks=len(tasks), gate_set_fingerprint=registry.fingerprint())
    for task in tasks:
        calls, _ = replay_task(task, registry, db)
        report.calls.extend(calls)
    return report


def main(argv: list[str] | None = None) -> int:
    from loguru import logger

    logger.remove()  # τ²-bench 도구가 남기는 정보 로그를 끈다 (도구 오류는 report에 따로 남는다)
    logger.add(sys.stderr, level="ERROR")
    report = replay_dev_set()
    print(f"개발 집합 {report.n_tasks}개 과제, 게이트를 거친 쓰기 호출 {len(report.calls)}개")
    print(f"게이트 묶음 지문 {report.gate_set_fingerprint}")
    print(f"막았을 호출 {len(report.blocks())}건 (승인된 예외 {len(KNOWN_CONFLICTS)}건), 판정 불가 {len(report.undecidable())}건")
    for c in report.calls:
        if c.blocking_gates or c.undecidable_gates or c.tool_error:
            print(f"  과제 {c.task_id} #{c.index} {c.tool_name}: 막음 {list(c.blocking_gates)}"
                  f" 판정 불가 {list(c.undecidable_gates)} 도구 오류 {c.tool_error}")
    unexpected, unused = report.unexpected_blocks(), report.unused_exceptions()
    malformed = report.malformed_argument_undecidables()
    for m in malformed:
        print(f"인자를 잘못 읽은 판정 불가: {m}")
    for b in unexpected:
        print(f"승인되지 않은 막음: {b}")
    for b in unused:
        print(f"더는 막히지 않는 예외 (목록에서 빼야 한다): {b}")
    return 1 if unexpected or unused or malformed else 0


if __name__ == "__main__":
    sys.exit(main())
