"""판정 기록 (JSON Lines). 검사한 쓰기 호출마다 한 줄을 남긴다.

담는 것 (docs/design.md 7절 "판정 기록"):
- 실행 맥락, 호출(이름, 인자, 지문), 게이트별 결과, 상태 조회, 종합 판정,
  에이전트에게 실제로 보낸 차단 문장, 우리 커밋과 게이트 묶음 지문.
- 호출 지문으로 시행별 차단 횟수와 같은 호출이 반복 차단된 횟수를 센다 (count_blocks).

가드 서버와 MCP 프록시도 같은 형식을 쓴다 (서버는 SQLite에 저장한다).
측정 기록과 섞이지 않게 기록마다 출처(source)를 남긴다:
- measurement: τ²-bench 측정 실행. 조건은 A-E.
- live: 가드 서버나 MCP 프록시가 실제 호출을 판정했다. 조건은 "service".
- replay: 저장된 실행 기록을 재생하며 판정했다 (모델 호출 없음). 조건은 "service".
요약 코드(eval.guard_stats)는 measurement 기록만 받는다.
"""

from __future__ import annotations

import json
import os
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

from tool_call_guard.core import Decision, Mode, StateRead, thaw
from tool_call_guard.feedback import FeedbackLevel


class DecisionRecordError(ValueError):
    """판정 기록의 항목이 서로 맞지 않는다."""


class RecordSource(str, Enum):
    MEASUREMENT = "measurement"
    LIVE = "live"
    REPLAY = "replay"


MEASUREMENT_CONDITIONS = ("A", "B", "C", "D", "E")  # 측정 조건 (agents.graph.CONDITIONS와 같다)
SERVICE_CONDITION = "service"  # 가드 서버와 MCP 프록시의 기록. 측정 조건 이름을 쓰지 않는다.


@dataclass(frozen=True)
class RunContext:
    """판정 기록의 실행 맥락.

    sim_id: 에이전트 객체마다 만드는 고유 ID. τ²-bench는 시행 번호를 에이전트에게 주지 않고,
    API 장애로 시행을 재시도하면 에이전트를 새로 만든다. 그래서 시행 번호 대신 이 ID로 기록을 묶고,
    요약할 때 결과 파일에 남은 시뮬레이션의 ID와 맞춰 본다 (끊긴 시도의 기록은 버린다).
    """

    run_name: str
    condition: str
    task_id: str
    sim_id: str  # 가드 서버와 프록시에서는 세션 ID
    source: RecordSource = RecordSource.MEASUREMENT

    def __post_init__(self) -> None:
        if not self.sim_id:
            raise DecisionRecordError("sim_id가 비어 있다")
        source = RecordSource(self.source)
        object.__setattr__(self, "source", source)
        if source is RecordSource.MEASUREMENT and self.condition not in MEASUREMENT_CONDITIONS:
            raise DecisionRecordError(f"측정 기록의 조건은 {MEASUREMENT_CONDITIONS} 중 하나다: {self.condition!r}")
        if source is not RecordSource.MEASUREMENT and self.condition != SERVICE_CONDITION:
            raise DecisionRecordError(
                f"{source.value} 기록의 조건은 {SERVICE_CONDITION!r}다 (측정 조건 이름을 쓰지 않는다): {self.condition!r}"
            )


@dataclass(frozen=True)
class DecisionRecord:
    run_name: str
    condition: str
    mode: str
    task_id: str
    sim_id: str
    turn: int | None
    attempt: int | None  # 이번 턴에서 몇 번째 재계획 뒤의 응답인가 (첫 응답은 0)
    call_id: str | None
    recorded_at: str
    tool_name: str
    arguments: dict[str, Any]
    call_fingerprint: str
    gate_results: list[dict[str, Any]]
    state_reads: list[dict[str, Any]]
    would_block: bool  # 종합 판정이 차단인가 (기록 모드에서도 계산한다)
    enforced: bool  # 실제로 실행을 막았는가 (차단 모드이고 차단 판정일 때만 True)
    withheld: bool  # 이 호출은 허용 판정이지만 같은 응답의 다른 호출이 막혀 실행되지 않았다
    blocking_gates: list[str]
    feedback_level: str | None
    message_sent: str | None  # 에이전트에게 보낸 차단 문장 전체. 막지 않았으면 None
    our_commit: str | None
    gate_set_fingerprint: str
    # 출처: measurement / live / replay. 이 필드가 생기기 전의 측정 기록 줄에는 없으므로 기본값을 둔다.
    source: str = RecordSource.MEASUREMENT.value

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DecisionRecord":
        return cls(**data)

    def to_json_line(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json_line(cls, line: str) -> "DecisionRecord":
        return cls(**json.loads(line))


def make_record(
    decision: Decision,
    context: RunContext,
    *,
    mode: Mode,
    gate_set_fingerprint: str,
    state_reads: Iterable[StateRead] = (),
    feedback_level: FeedbackLevel | None = None,
    message_sent: str | None = None,
    turn: int | None = None,
    attempt: int | None = None,
    withheld: bool = False,
    our_commit: str | None = None,
    recorded_at: datetime | None = None,
) -> DecisionRecord:
    if not decision.checked:
        raise DecisionRecordError("쓰기 호출이 아니어서 검사하지 않은 호출은 기록하지 않는다")
    enforced = mode is Mode.ENFORCE and decision.blocked
    if enforced and (feedback_level is None or not message_sent):
        raise DecisionRecordError("실제로 막았으면 응답 수준과 보낸 차단 문장이 있어야 한다")
    if not enforced and (feedback_level is not None or message_sent is not None):
        raise DecisionRecordError("막지 않았으면 응답 수준과 차단 문장이 없어야 한다")
    if withheld and (mode is not Mode.ENFORCE or decision.blocked):
        raise DecisionRecordError("withheld는 차단 모드에서, 이 호출 자체는 막히지 않았을 때만 쓴다")

    call = decision.call
    return DecisionRecord(
        run_name=context.run_name,
        condition=context.condition,
        mode=mode.value,
        task_id=context.task_id,
        sim_id=context.sim_id,
        turn=turn,
        attempt=attempt,
        call_id=call.call_id,
        recorded_at=(recorded_at or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        tool_name=call.name,
        arguments=json.loads(json.dumps(thaw(call.arguments), default=str)),
        call_fingerprint=call.fingerprint(),
        gate_results=[
            {
                "gate_id": r.gate_id,
                "outcome": r.outcome.value,
                "rule_refs": list(r.rule_refs),
                "reason": r.reason,
                "hint": r.hint,
                "facts": json.loads(json.dumps(thaw(r.facts), default=str)),
                "undecidable_reason": r.undecidable_reason,
                "undecidable_source": r.undecidable_source.value if r.undecidable_source else None,
            }
            for r in decision.results
        ],
        state_reads=[{"method": s.method, "key": list(s.key), "found": s.found} for s in state_reads],
        would_block=decision.blocked,
        enforced=enforced,
        withheld=withheld,
        blocking_gates=[r.gate_id for r in decision.blocking_results],
        feedback_level=feedback_level.value if feedback_level is not None else None,
        message_sent=message_sent,
        our_commit=our_commit,
        gate_set_fingerprint=gate_set_fingerprint,
        source=context.source.value,
    )


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    """같은 파일에는 같은 잠금을 준다. DecisionLog 객체가 달라도 파일이 같으면 잠금을 공유한다."""
    key = os.path.normcase(str(path.resolve()))
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


class DecisionLog:
    """판정 기록 파일 (JSON Lines). 덧붙이기만 한다.

    τ²-bench는 시행을 여러 스레드에서 동시에 돌린다 (`--max-concurrency`). 여러 시행이 같은 파일에
    쓰므로, 파일마다 하나인 잠금 안에서 한 줄을 통째로 쓰고 비운다. 줄이 섞이거나 끊기지 않는다.
    한 프로세스 안의 스레드만 다룬다 (τ²-bench는 스레드를 쓴다).
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = _lock_for(self.path)

    def append(self, record: DecisionRecord) -> None:
        line = record.to_json_line() + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    def read(self) -> list[DecisionRecord]:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as f:
            return [DecisionRecord.from_json_line(line) for line in f if line.strip()]


TrialKey = tuple[str, str, str, str]  # (run_name, condition, task_id, sim_id)


def count_blocks(records: Iterable[DecisionRecord]) -> dict[TrialKey, dict[str, int]]:
    """시행별로 차단 판정 수와, 같은 호출(같은 지문)이 다시 차단된 횟수를 센다.

    시행은 (run_name, condition, task_id, sim_id)로 구분한다. 여러 실행이나 조건의 기록이
    한 목록에 섞여 있어도 서로 합쳐지지 않는다. 끊긴 시도의 기록을 빼는 것은 호출하는 쪽이 한다
    (eval.guard_stats).

    blocked: 차단 판정 수 (기록 모드에서는 "막았을" 수)
    repeated: 같은 시행에서 이미 차단된 지문이 다시 차단된 횟수 (첫 차단은 세지 않는다)
    """
    per_trial: dict[TrialKey, Counter[str]] = {}
    for r in records:
        if r.would_block:
            key = (r.run_name, r.condition, r.task_id, r.sim_id)
            per_trial.setdefault(key, Counter())[r.call_fingerprint] += 1
    return {
        key: {"blocked": sum(c.values()), "repeated": sum(n - 1 for n in c.values())}
        for key, c in per_trial.items()
    }


ConditionKey = tuple[str, str]  # (run_name, condition)


def count_undecidable(records: Iterable[DecisionRecord]) -> dict[ConditionKey, dict[str, int]]:
    """실행·조건별로 판정 불가 결과 수를 출처에 따라 따로 센다 (게이트 결과 단위).

    gate: 게이트가 스스로 판정 불가를 냈다 (정책이 모호함, 필요한 항목이 없음 등)
    state_unavailable: 상태 읽기 실패를 등록기가 판정 불가로 바꿨다.
        측정 모드(StateFailurePolicy.RAISE)에서는 실행이 멈추므로 항상 0이어야 한다.
    """
    out: dict[ConditionKey, dict[str, int]] = {}
    for r in records:
        counts = out.setdefault((r.run_name, r.condition), {"gate": 0, "state_unavailable": 0})
        for g in r.gate_results:
            if g["outcome"] == "undecidable":
                counts[g.get("undecidable_source") or "gate"] += 1
    return out
