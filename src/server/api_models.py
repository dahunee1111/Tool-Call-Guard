"""운영 엔드포인트의 응답 모양 (docs/design-site.md 6절 "운영 API의 변경"). 보고용 응답은 server.report_models에 있다."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

Verdict = Literal["allow", "block", "needs_approval"]


class UndecidableOut(BaseModel):
    gate_id: str
    source: str | None


class CheckOut(BaseModel):
    verdict: Verdict
    checked: bool
    would_block: bool
    blocking_gates: list[str]
    undecidable: list[UndecidableOut]
    message: str | None
    guard_error: bool  # 자세한 내용은 내보내지 않는다 (guard_errors 표에만)
    unknown_tool: bool
    decision_id: int | None
    approval_id: str | None
    approval_expires_at: str | None  # 승인 필요가 아니면 null
    approval_reasons: list[str]


class DecisionOut(BaseModel):
    id: int
    verdict: Verdict
    record: dict[str, Any]  # 측정과 같은 판정 기록 (tool_call_guard.log.DecisionRecord)


class DecisionsOut(BaseModel):
    items: list[DecisionOut]
    next_after_id: int | None


class ApprovalCall(BaseModel):
    name: str
    arguments: dict[str, Any]
    call_id: str | None
    run_name: str
    session_id: str


class UndecidableGate(BaseModel):
    gate_id: str
    undecidable_reason: str | None
    undecidable_reason_ko: str | None  # 옮긴 글이 없거나 보고용 API 없이 뜬 서버이면 null


class ApprovalOut(BaseModel):
    approval_id: str
    decision_id: int
    status: Literal["pending", "approved", "rejected", "expired"]
    reasons: list[str]
    requested_at: str
    expires_at: str
    decided_at: str | None  # 만료된 항목이면 만료로 바꾼 시각
    decided_by: str | None
    note: str | None
    recheck_decision_id: int | None
    call: ApprovalCall
    gates: list[UndecidableGate]  # 판정 불가인 게이트


class ApprovalsOut(BaseModel):
    now: str  # 서버의 시각. 브라우저의 시계와 맞춘다
    items: list[ApprovalOut]


class ActivityGate(BaseModel):
    gate_id: str
    outcome: str


class ActivityItem(BaseModel):
    seq: int
    kind: Literal["decision", "unknown_tool", "guard_error"]
    tool: str
    arguments: dict[str, Any]
    verdict: Verdict
    gates: list[ActivityGate]
    outcome: Literal["waiting", "executed", "upstream_error", "not_executed", "rejected", "expired", "recheck_blocked"] | None
    executor: Literal["proxy", "caller"]
    approval_id: str | None
    recorded_at: str


class ActivityOut(BaseModel):
    items: list[ActivityItem]
