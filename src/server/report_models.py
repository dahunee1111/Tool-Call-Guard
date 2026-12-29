"""보고용 API의 응답 모양 (docs/design-site.md 6절). OpenAPI의 모양과 응답의 키 순서가 여기서 정해진다.

결과 숫자는 Num으로 준다: 값과, 그 값이 적힌 파일과 JSON 포인터. 시행 목록과 단계 목록의 숫자(메시지 번호, 시행별
개수)는 양이 많아 하나하나 출처를 달지 않고, 응답마다 원본을 한 번 적는다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- 값과 출처


class Source(_Out):
    file: str  # 저장소 루트 기준, / 구분
    pointer: str  # RFC 6901


class DocRef(_Out):
    file: str
    sections: list[str]


class Num(_Out):
    value: int | float | None
    unit: Literal["count", "ratio", "pp", "usd"]
    source: Source


class TextNum(Num):
    format: Literal["int", "pp_signed", "pp_int", "usd_int"]  # 문장 속에서 쓰는 표기


class Interval(_Out):
    low: Num
    high: Num
    confidence: Num


class Fact(_Out):
    value: str
    source: Source


class Text(_Out):
    text: str  # {이름} 자리를 numbers로 채운다
    numbers: dict[str, TextNum]


class Scope(_Out):
    """무엇을 센 숫자인지. 범위가 다른 숫자를 섞지 않게 함께 준다."""

    id: str
    name: str
    n_runs: Num


# ---------------------------------------------------------------- 결과


class ViolationRow(_Out):
    run: str
    condition: str
    label: str
    violation_trials: Num
    blocked_trials: Num
    n_trials: Num


class RecoveryRow(_Out):
    run: str
    condition: str
    label: str
    passed: Num
    n: Num
    rate: Num
    interval: Interval
    n_tasks: Num
    trials_per_task: Num
    not_scored: Num


class GoldReplay(_Out):
    blocked: Num
    total: Num
    dev_total: Num
    test_total: Num


class Comparison(_Out):
    split: Literal["dev", "test"]
    compare: str
    compare_label: str
    baseline: str
    baseline_label: str
    role: str
    metric: Literal["final"]
    diff: Num
    interval: Interval


class ResultRow(_Out):
    run: str
    condition: str
    label: str
    n_trials: Num
    final: Num
    db: Num
    not_scored: Num
    pass_hat_5: Num


class Split(_Out):
    split: Literal["dev", "test"]
    n_tasks: Num
    rows: list[ResultRow]
    comparisons: list[Comparison]
    covered_violations: list[ViolationRow]


class UncoveredCall(_Out):
    run: str
    task: str
    trial: int
    message_index: int
    policy_line: int


class UncoveredByCondition(_Out):
    run: str
    condition: str
    label: str
    checked_calls: Num
    calls: Num
    trials: Num
    n_trials: Num
    found: list[UncoveredCall]


class UncoveredBeforeTest(_Out):
    scope: Scope
    recomputed_in_ci: bool
    checked_calls: Num
    calls: Num
    found: list[UncoveredCall]


class Uncovered(_Out):
    policy_line: int
    held_candidate: str
    what: str
    tools: list[str]
    checked_calls: Num
    calls: Num
    trials: Num
    by_condition: list[UncoveredByCondition]
    before_test: UncoveredBeforeTest


class FailureTypeCount(_Out):
    type: str
    total: Num
    ambiguous_trials: Num
    counts: dict[str, Num]


class FailureGroup(_Out):
    name: str
    total: Num
    types: list[FailureTypeCount]


class Failures(_Out):
    total: Num
    by_condition: dict[str, Num]
    covered_by_gates: Num
    groups: list[FailureGroup]


class Expectation(_Out):
    expectation: str
    original: str
    result: Text
    held: bool
    doc_ref: DocRef


class Bootstrap(_Out):
    n: Num
    confidence: Num
    method: Fact
    unit: Fact


class Measurement(_Out):
    agent_llm: Fact
    agent_thinking: Fact
    user_llm: Fact
    tau2_commit: Fact
    num_trials: Num
    communicate_scorer: Fact
    bootstrap: Bootstrap
    measured_code_sha256: Fact
    measured_code_tag: Fact
    gate_set_fingerprint: Fact
    gate_count: int


class ResultsOut(_Out):
    splits: list[Split]
    recovery: list[RecoveryRow]
    uncovered_violations: list[Uncovered]
    failures: Failures
    expectations: list[Expectation]
    measurement: Measurement


# ---------------------------------------------------------------- 메타, 개요


class RunInfo(_Out):
    run: str
    label: str
    split: Literal["dev", "focus", "test"]
    condition: str
    mode: Literal["record", "enforce"]  # record는 기록만 하고 막지 않는다
    feedback_level: Literal["block_only", "with_reason", "with_hint"] | None  # 막았을 때 에이전트에게 보내는 글의 범위


class MetaOut(_Out):
    measured_code_sha256: str
    gate_set_fingerprint: str
    tau2_commit: str
    agent_llm: str
    user_llm: str
    runs: list[RunInfo]
    sources: list[Source]


class TrialRef(_Out):
    run: str
    task: str
    trial: int


class ExampleCall(_Out):
    tool: str
    message_index: int
    blocked: bool
    decision: Source
    lines: list[Text]


class NoticeOriginal(_Out):
    reason: Source
    fix: Source


class ExampleNotice(_Out):
    gate_id: str
    policy_line: int
    reason: Text
    fix: Text
    original: NoticeOriginal


class Example(_Out):
    ref: TrialRef
    calls: list[ExampleCall]
    notice: ExampleNotice


class Tasks(_Out):
    dev: Num
    test: Num


class Spend(_Out):
    scope: Scope
    runs: Num
    calls: Num
    cost: Num


class OverviewOut(_Out):
    gate_count: int
    example: Example
    covered_violations: list[ViolationRow]
    recovery: list[RecoveryRow]
    gold_replay: GoldReplay
    main_comparisons: list[Comparison]
    uncovered_trials: Num
    tasks: Tasks
    spend: Spend


# ---------------------------------------------------------------- 게이트, 한계


class PolicyLine(_Out):
    line: int
    text: str


class GateCounts(_Out):
    checked: Num
    would_block: Num
    enforced: Num
    undecidable: Num


class Gate(_Out):
    number: str
    gate_id: str
    version: int
    tools: list[str]
    target: str
    blocks_when: str
    policy: list[PolicyLine]
    counts: GateCounts


class GateTotals(_Out):
    would_block: Num
    undecidable: Num


class GateScope(_Out):
    name: str
    runs: Num
    write_calls: Num
    blocking_gates: Num
    blocked_tasks: Num


class Precision(_Out):
    correct: Num
    total: Num


class UnjudgedFailures(_Out):
    scope: Scope
    count: Num
    total: Num


class GatesOut(_Out):
    gates: list[Gate]
    totals: GateTotals
    scope: GateScope
    precision: Precision
    gold_replay: GoldReplay
    unjudged_failures: UnjudgedFailures
    uncovered_trials: Num


class LimitItem(_Out):
    id: str
    title: Text
    body: Text
    doc_ref: DocRef


class LimitGroup(_Out):
    title: str
    items: list[LimitItem]


class LimitsOut(_Out):
    groups: list[LimitGroup]


# ---------------------------------------------------------------- 실행 기록


class TrialCounts(_Out):
    messages: int
    write_calls: int
    would_block: int
    enforced: int
    undecidable: int  # 판정 불가인 게이트가 하나라도 있는 쓰기 호출의 수
    replans: int
    duration_s: float


class FailureType(_Out):
    type: str  # 결과 응답의 묶음을 찾는 이름
    written: str  # 분류표의 표기
    label: str  # 화면에 쓰는 이름
    ambiguous: bool


class TrialSummary(_Out):
    task: str
    trial: int
    passed: bool
    counts: TrialCounts
    failure_type: FailureType | None


class Featured(_Out):
    ref: TrialRef
    name: str
    caption: str


class RunTrials(_Out):
    run: str
    label: str
    split: Literal["dev", "focus", "test"]
    condition: str
    mode: Literal["record", "enforce"]  # record는 기록만 하고 막지 않는다
    feedback_level: Literal["block_only", "with_reason", "with_hint"] | None  # 막았을 때 에이전트에게 보내는 글의 범위
    origin: Literal["final", "excerpt"]
    source: Source
    trials: list[TrialSummary]


class RunsOut(_Out):
    featured: list[Featured]
    runs: list[RunTrials]


class Call(_Out):
    id: str
    name: str
    arguments: dict[str, Any]


class GateOutcome(_Out):
    gate_id: str
    outcome: str
    reason: str | None
    hint: str | None
    reason_ko: str | None  # 이유와 고치는 법을 옮긴 글. 원문이나 옮긴 글이 없으면 null
    hint_ko: str | None
    rule_refs: list[str]
    policy_lines: list[int]
    undecidable_reason: str | None
    undecidable_reason_ko: str | None  # 옮긴 글이 없으면 null


class StepDecision(_Out):
    would_block: bool
    enforced: bool
    withheld: bool
    gates: list[GateOutcome]


class Step(_Out):
    index: int
    message_index: int
    kind: Literal["user", "agent", "tool_call", "tool_result", "gate_decision", "blocked_call", "block_message", "replan"]
    text: str | None = None
    text_ko: str | None = None  # 옮긴 글. 고른 기록의 대화와 차단 문장에만 있다
    call: Call | None = None
    call_id: str | None = None  # 이 단계가 어느 호출의 것인지 (호출, 결과, 판정, 차단 문장)
    is_error: bool | None = None
    decision: StepDecision | None = None


class Fold(_Out):
    from_message: int
    to_message: int
    messages: int
    tool_calls: int
    name: str


class TrialSource(_Out):
    file: str  # 원본. 발췌한 시행의 원본은 커밋하지 않았다
    sha256: str
    simulation_id: str
    excerpt_file: str | None  # 발췌한 시행을 실제로 읽은 파일


class TrialOut(_Out):
    ref: TrialRef
    run_label: str
    mode: Literal["record", "enforce"]  # record는 기록만 하고 막지 않는다
    feedback_level: Literal["block_only", "with_reason", "with_hint"] | None  # 막았을 때 에이전트에게 보내는 글의 범위
    name: str | None
    caption: str | None
    origin: Literal["final", "excerpt"]
    excerpt_reason: str | None
    passed: bool
    db: float | None
    communicate: float | None
    termination_reason: str
    counts: TrialCounts
    failure_type: FailureType | None
    translated: Literal["conversation", "gate_texts", "none"]  # 무엇을 옮긴 글이 있는지. 판정 불가의 이유도 게이트의 글이다
    source: TrialSource
    steps: list[Step]
    folds: list[Fold]
