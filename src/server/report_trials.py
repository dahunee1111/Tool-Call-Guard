"""시행 하나를 단계 목록과 접힌 구간으로 바꾼다 (docs/design-site.md 결정 8 보충).

입력은 τ²-bench의 시행 기록(messages)과 판정 기록(decisions.jsonl의 줄)이다. 둘은 호출 ID로 잇는다.
쓰기 도구의 목록은 필요 없다. 판정 기록이 있는 호출이 쓰기 호출이다.
맞지 않는 것(이어지지 않는 판정, 다른 차단 문장)이 하나라도 있으면 실패한다. 조용히 빠뜨리지 않는다.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from server.report_files import ReportDataError
from server.report_models import Call, Fold, GateOutcome, Step, StepDecision

SHOWN_BEFORE_WRITE = 3  # 쓰기 호출 앞에서 펼쳐 둘 메시지 수
MIN_FOLD = 3  # 이보다 짧은 구간은 접지 않는다


def guard_info(message: Mapping[str, Any]) -> Mapping[str, Any]:
    """우리 에이전트 루프가 메시지에 남긴 기록. 사용자 메시지와 첫 인사에는 없다."""
    return (message.get("raw_data") or {}).get("tool_call_guard") or {}


def sim_id_of(messages: Sequence[Mapping[str, Any]]) -> str:
    ids = {g["sim_id"] for m in messages if (g := guard_info(m))}
    if len(ids) != 1:
        raise ReportDataError(f"시행의 sim_id가 하나가 아니다: {sorted(ids)}")
    return ids.pop()


def _decision(record: Mapping[str, Any]) -> StepDecision:
    return StepDecision(
        would_block=record["would_block"], enforced=record["enforced"], withheld=record["withheld"],
        gates=[GateOutcome(**{k: g[k] for k in GateOutcome.model_fields}) for g in record["gate_results"]],
    )


def build_steps(messages: Sequence[Mapping[str, Any]], decisions: Sequence[Mapping[str, Any]]) -> list[Step]:
    waiting = {d["call_id"]: d for d in decisions}
    if len(waiting) != len(decisions):
        raise ReportDataError("판정 기록의 호출 ID가 겹친다")
    steps: list[Step] = []

    def add(kind: str, message_index: int, **fields: Any) -> None:
        steps.append(Step(index=len(steps), message_index=message_index, kind=kind, **fields))

    def add_call(kind: str, i: int, call: Mapping[str, Any]) -> Mapping[str, Any] | None:
        add(kind, i, call=Call(**{k: call[k] for k in Call.model_fields}), call_id=call["id"])
        record = waiting.pop(call["id"], None)
        if record is not None:
            if (record["tool_name"], record["arguments"]) != (call["name"], call["arguments"]):
                raise ReportDataError(f"판정 기록과 호출이 다르다: {call['id']}")
            add("gate_decision", i, call_id=call["id"], decision=_decision(record))
        return record

    for i, m in enumerate(messages):
        if m["role"] == "user":
            add("user", i, text=m["content"])
        elif m["role"] == "tool":
            add("tool_result", i, text=m["content"], call_id=m["id"], is_error=m["error"])
        elif m["role"] == "assistant":
            attempts = guard_info(m).get("blocked_attempts", [])
            if len(attempts) != guard_info(m).get("replans", 0):
                raise ReportDataError(f"메시지 {i}: 막힌 시도와 다시 계획한 수가 다르다")
            for attempt in attempts:  # 막힌 호출은 대화에 없다. 뒤따르는 메시지에 남긴 기록에서 되살린다
                sent = {r["id"]: r["content"] for r in attempt["tool_results"]}
                for call in attempt["tool_calls"]:
                    record = add_call("blocked_call", i, call)
                    message = sent[call["id"]]
                    if record is not None and record["message_sent"] not in (None, message):
                        raise ReportDataError(f"차단 문장이 판정 기록과 다르다: {call['id']}")
                    add("block_message", i, text=message, call_id=call["id"])
                add("replan", i)
            if m["content"]:
                add("agent", i, text=m["content"])
            for call in m.get("tool_calls") or []:
                add_call("tool_call", i, call)
        else:
            raise ReportDataError(f"메시지 {i}: 모르는 역할 {m['role']}")
    if waiting:
        raise ReportDataError(f"호출과 이어지지 않는 판정 기록이 있다: {sorted(waiting)}")
    return steps


def fold_name(tools: Sequence[str], words: Mapping[str, Any]) -> str:
    """구간의 도구로 이름을 만든다. 나온 순서대로 잇고 같은 낱말은 한 번만 쓴다. 낱말은 results/curated/runs.json에 있다."""
    def word(tool: str) -> str:
        for rule in words["tools"]:
            if tool == rule["value"] or (rule["match"] == "prefix" and tool.startswith(rule["value"])):
                return rule["name"]
        return words["other_tool"]

    return words["separator"].join(dict.fromkeys(word(t) for t in tools)) or words["no_tool"]


def build_folds(messages: Sequence[Mapping[str, Any]], steps: Sequence[Step], words: Mapping[str, Any]) -> list[Fold]:
    executed = {s.message_index for s in steps if s.kind == "tool_call"}
    tools: dict[int, list[str]] = {}
    for s in steps:
        if s.kind == "tool_call" and s.call is not None:
            tools.setdefault(s.message_index, []).append(s.call.name)
    writes = {s.message_index for s in steps if s.kind in ("gate_decision", "blocked_call")}
    if not writes:
        return []
    agents = [i for i, m in enumerate(messages) if m["role"] == "assistant"]
    shown = {next(i for i, m in enumerate(messages) if m["role"] == "user")}
    for w in writes:
        # 막히기만 한 호출은 바로 이 메시지가 "다음 에이전트 메시지"다. 실행된 호출이 있으면 그 결과 뒤의 것까지 편다
        last = next((a for a in agents if a > w), len(messages) - 1) if w in executed else w
        shown.update(range(max(0, w - SHOWN_BEFORE_WRITE), last + 1))

    folds: list[Fold] = []
    start = 0
    for end in [*sorted(shown), len(messages)]:
        if end - start >= MIN_FOLD:
            inside = [t for i in range(start, end) for t in tools.get(i, [])]
            folds.append(Fold(from_message=start, to_message=end - 1, messages=end - start, tool_calls=len(inside),
                              name=fold_name(inside, words)))
        start = end + 1
    return folds
