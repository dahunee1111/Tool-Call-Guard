"""시행 하나를 단계 목록과 접힌 구간으로 바꾼다 (docs/design-site.md 결정 8 보충).

입력은 τ²-bench의 시행 기록(messages)과 판정 기록(decisions.jsonl의 줄)이다. 둘은 호출 ID로 잇는다.
쓰기 도구의 목록은 필요 없다. 판정 기록이 있는 호출이 쓰기 호출이다.
맞지 않는 것(이어지지 않는 판정, 다른 차단 문장)이 하나라도 있으면 실패한다. 조용히 빠뜨리지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class GateNotes:
    """판정 기록에 없지만 화면에 필요한 것: 정책 줄 번호(게이트 코드)와 판정 불가 이유의 한국어(gates_ko.json)."""

    policy_lines: Mapping[str, tuple[int, ...]]
    reasons_ko: Mapping[str, str]
    malformed_prefix: str
    malformed_ko: str
    # 게이트의 글을 옮긴 것 (translations.json). 원문 → 옮긴 글, 그리고 돌려준 글을 만들 때 쓰는 이름표
    texts_ko: Mapping[str, str] = field(default_factory=dict)
    labels: Mapping[str, str] = field(default_factory=dict)

    def korean(self, reason: str | None) -> str | None:
        if reason is None:
            return None
        return self.malformed_ko if reason.startswith(self.malformed_prefix) else self.reasons_ko.get(reason)

    def outcome(self, result: Mapping[str, Any]) -> GateOutcome:
        gate_id, refs = result["gate_id"], result["rule_refs"]
        lines = self.policy_lines.get(gate_id)
        if lines is None or [str(n) for n in lines] != [ref.split(":")[-1] for ref in refs]:
            raise ReportDataError(f"{gate_id}: 판정 기록의 정책 줄이 게이트 코드와 다르다: {refs}")
        return GateOutcome(**{k: result[k] for k in ("gate_id", "outcome", "reason", "hint", "rule_refs", "undecidable_reason")},
                           reason_ko=self.texts_ko.get(result["reason"]), hint_ko=self.texts_ko.get(result["hint"]),
                           policy_lines=list(lines), undecidable_reason_ko=self.korean(result["undecidable_reason"]))

    def message_ko(self, sent: str, gates: Sequence[GateOutcome]) -> str | None:
        """에이전트에게 돌려준 글의 한국어. 첫 줄과, 막은 게이트마다 그 글에 든 이유와 고치는 법이다. 하나라도 옮긴 글이 없으면 null."""
        parts = [self.texts_ko.get(sent.split("\n")[0])]
        for g in gates:
            if g.outcome != "block":
                continue
            for key, original, korean in (("reason", g.reason, g.reason_ko), ("hint", g.hint, g.hint_ko)):
                if original and original in sent:
                    parts.append(korean and f"**{self.labels[key]}** {korean}")
        return None if None in parts else "\n\n".join(p for p in parts if p)


def translated(steps: Sequence[Step], conversation: bool) -> str:
    """옮긴 글이 무엇에 있는지. 게이트의 글은 이유, 고치는 법, 판정 불가의 이유, 에이전트에게 돌려준 글이다."""
    if conversation:
        return "conversation"
    gates = [g for s in steps if s.decision for g in s.decision.gates]
    told = any(s.kind == "block_message" for s in steps) or any(g.reason or g.hint or g.undecidable_reason for g in gates)
    return "gate_texts" if told else "none"


def check_mode(decisions: Sequence[Mapping[str, Any]], mode: str, feedback_level: str | None) -> None:
    """판정 기록이 목록에 적힌 모드로 돌았는지 본다. 화면은 모드에 따라 "차단"과 "막았을 호출"을 나눠 쓴다."""
    for d in decisions:
        if d["mode"] != mode or (d["enforced"] and d["feedback_level"] != feedback_level):
            raise ReportDataError(f"판정 기록의 모드가 실행 목록과 다르다: {d['call_id']} ({d['mode']}, {d['feedback_level']})")


def _decision(record: Mapping[str, Any], notes: GateNotes) -> StepDecision:
    return StepDecision(
        would_block=record["would_block"], enforced=record["enforced"], withheld=record["withheld"],
        gates=[notes.outcome(g) for g in record["gate_results"]],
    )


def build_steps(messages: Sequence[Mapping[str, Any]], decisions: Sequence[Mapping[str, Any]], notes: GateNotes,
                messages_ko: Mapping[int, str] | None = None) -> list[Step]:
    korean = messages_ko or {}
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
            add("gate_decision", i, call_id=call["id"], decision=_decision(record, notes))
        return record

    for i, m in enumerate(messages):
        if m["role"] == "user":
            add("user", i, text=m["content"], text_ko=korean.get(i))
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
                    gates = [notes.outcome(g) for g in record["gate_results"]] if record is not None else []
                    add("block_message", i, text=message, text_ko=notes.message_ko(message, gates), call_id=call["id"])
                add("replan", i)
            if m["content"]:
                add("agent", i, text=m["content"], text_ko=korean.get(i))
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


def _shown_around(messages: Sequence[Mapping[str, Any]], write: int, executed: bool) -> range:
    """쓰기 호출 하나의 앞뒤에서 펼쳐 둘 범위: 앞의 메시지 3개부터, 결과를 보고 에이전트가 글로 답한 메시지까지.

    도구 호출과 그 결과가 접힌 구간의 안팎으로 갈리지 않게 양 끝을 옮긴다.
    """
    first, last = max(0, write - SHOWN_BEFORE_WRITE), write  # 막히기만 했으면 이 메시지가 답이다
    if executed:
        last = next((i for i in range(write + 1, len(messages)) if messages[i]["role"] == "assistant" and messages[i]["content"]),
                    len(messages) - 1)
    while first < write and messages[first]["role"] == "tool":
        first += 1
    while last + 1 < len(messages) and messages[last + 1]["role"] == "tool":
        last += 1
    return range(first, last + 1)


def build_folds(messages: Sequence[Mapping[str, Any]], steps: Sequence[Step], words: Mapping[str, Any]) -> list[Fold]:
    tools: dict[int, list[str]] = {}
    for s in steps:
        if s.kind == "tool_call" and s.call is not None:
            tools.setdefault(s.message_index, []).append(s.call.name)
    writes = {s.message_index for s in steps if s.kind in ("gate_decision", "blocked_call")}
    if not writes:
        return []
    shown = {next(i for i, m in enumerate(messages) if m["role"] == "user")}
    for w in writes:
        shown.update(_shown_around(messages, w, executed=w in tools))

    folds: list[Fold] = []
    start = 0
    for end in [*sorted(shown), len(messages)]:
        if end - start >= MIN_FOLD:
            inside = [t for i in range(start, end) for t in tools.get(i, [])]
            folds.append(Fold(from_message=start, to_message=end - 1, messages=end - start, tool_calls=len(inside),
                              name=fold_name(inside, words)))
        start = end + 1
    return folds
