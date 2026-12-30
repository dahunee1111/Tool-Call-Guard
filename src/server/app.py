"""가드 서버 (FastAPI). 판정 서비스(GuardService)와 저장소(Store)를 HTTP로 감싼다.

판정 로직은 없다. /v1/check는 요청을 ToolCall로 바꿔 GuardService.check()에 넘기고, 결과를 저장하고 돌려준다.
보고용 읽기 API(server.report)는 만들어 둔 응답을 넘겨받았을 때만 붙인다. 빌드한 웹(server.site)은 폴더를 받았을 때만 내준다.
판정 동작(모드, 응답 수준, 실패 처리, 승인 도구)은 서버 설정이다. 요청은 맥락(context)과 호출(call)만 준다.

판정 요청에는 agent 키, 기록 조회와 승인과 설정에는 operator 키가 필요하다 (server.auth). /health와 보고용 API는
키가 없다. 키를 주지 않고 만든 앱에서는 키가 필요한 엔드포인트가 모두 막힌다. 남는 한계는 docs/limitations.md 6절에 있다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Sequence

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from server.api_models import ActivityOut, ApprovalOut, ApprovalsOut, CheckOut, DecisionOut, DecisionsOut
from server.auth import Keys, keyed_router
from server.config import APPROVAL_TIMEOUT_DEFAULT, check_approval_timeout, check_cors_origins
from server.report import Report, report_router
from server.site import SiteFiles
from server.store import ApprovalStateError, NotFoundError, Store
from tool_call_guard.core import ToolCall
from tool_call_guard.service import CheckRequestContext, GuardService


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # 모르는 항목(예: mode, feedback_level)은 422로 거부한다


class ContextIn(_Strict):
    run_name: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    task_id: str = ""
    turn: int | None = None


class CallIn(_Strict):
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    call_id: str | None = None


class CheckIn(_Strict):
    context: ContextIn
    call: CallIn


class DecideIn(_Strict):
    by: str = Field(min_length=1, description="승인자 이름. 자기 신고이며 확인하지 않는다 (operator 키는 여럿이 나눠 쓸 수 있다).")
    note: str | None = None


class HealthOut(BaseModel):
    status: Literal["ok"]


class KeysOut(BaseModel):
    """키가 설정됐는지만 알린다."""

    agent: bool
    operator: bool


class ConfigOut(BaseModel):
    status: Literal["ok"]
    gates: list[str]
    gate_set_fingerprint: str
    state_failure_policy: str
    mode: str
    feedback_level: str
    on_gate_error: str
    on_undecidable: str
    approval_tools: list[str]
    on_unknown_tool: str
    source: str
    our_commit: str | None
    report: bool  # 보고용 API가 붙었는지
    cors_origins: list[str]
    approval_timeout: float  # 초
    keys: KeysOut


def _record_out(item: dict[str, Any]) -> dict[str, Any]:
    return {"id": item["id"], "verdict": item["verdict"], "record": item["record"].to_dict()}


def create_app(service: GuardService, store: Store, report: Report | None = None, *, keys: Keys | None = None,
               cors_origins: Sequence[str] = (), approval_timeout: float = APPROVAL_TIMEOUT_DEFAULT,
               site_dir: Path | None = None) -> FastAPI:
    check_cors_origins(cors_origins)
    check_approval_timeout(approval_timeout)
    app = FastAPI(title="Tool Call Guard server", version="0.1.0")
    cfg = service.config
    keys = keys if keys is not None else Keys()
    agent, operator, either = keyed_router(keys, "agent"), keyed_router(keys, "operator"), keyed_router(keys, "agent", "operator")
    if cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(cors_origins), allow_methods=["GET", "POST"],
                           allow_headers=["Authorization", "Content-Type"], allow_credentials=False)

    @app.get("/health")
    def health() -> HealthOut:
        return HealthOut(status="ok")

    @operator.get("/v1/config", response_model=ConfigOut)
    def config() -> dict[str, Any]:
        return {
            "status": "ok",
            "gates": sorted(f"{g.gate_id}@{g.version}" for t in sorted(service.registry.write_tools) for g in service.registry.gates_for(t)),
            "gate_set_fingerprint": service.gate_set_fingerprint,
            "state_failure_policy": service.registry.on_state_unavailable.value,
            "mode": cfg.mode.value,
            "feedback_level": cfg.feedback_level.value,
            "on_gate_error": cfg.on_gate_error.value,
            "on_undecidable": cfg.on_undecidable.value,
            "approval_tools": sorted(cfg.approval_tools),
            "on_unknown_tool": cfg.on_unknown_tool.value,
            "source": cfg.source.value,
            "our_commit": service.our_commit,
            "report": report is not None,
            "cors_origins": list(cors_origins),
            "approval_timeout": approval_timeout,
            "keys": {"agent": keys.has("agent"), "operator": keys.has("operator")},
        }

    @agent.post("/v1/check", response_model=CheckOut)
    def check(body: CheckIn) -> dict[str, Any]:
        call = ToolCall(body.call.name, body.call.arguments, body.call.call_id)
        ctx = CheckRequestContext(body.context.run_name, body.context.session_id, body.context.task_id, body.context.turn)
        out = service.check(call, ctx)

        saved = store.record_call(call, ctx, out, cfg, executor="caller", approval_timeout=approval_timeout)
        decision = out.decision
        return {
            "verdict": out.verdict.value,
            "checked": out.checked,
            "would_block": bool(decision and decision.blocked),
            "blocking_gates": [r.gate_id for r in decision.blocking_results] if decision else [],
            "undecidable": [
                {"gate_id": r.gate_id, "source": r.undecidable_source.value if r.undecidable_source else None}
                for r in (decision.undecidable_results if decision else ())
            ],
            "message": out.message,
            "guard_error": out.guard_error is not None,
            "unknown_tool": out.unknown_tool,
            "decision_id": saved.ref_id if saved and saved.kind == "decision" else None,
            "approval_id": saved.approval_id if saved else None,
            "approval_expires_at": saved.expires_at if saved else None,
            "approval_reasons": list(out.approval_reasons),
        }

    @operator.get("/v1/decisions", response_model=DecisionsOut)
    def list_decisions(
        run_name: str | None = None,
        session_id: str | None = None,
        verdict: Literal["allow", "block", "needs_approval"] | None = None,
        after_id: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = store.list_decisions(run_name=run_name, session_id=session_id, verdict=verdict, after_id=after_id, limit=limit)
        return {"items": [_record_out(i) for i in items], "next_after_id": items[-1]["id"] if len(items) == limit else None}

    @operator.get("/v1/decisions/{decision_id}", response_model=DecisionOut)
    def get_decision(decision_id: int) -> dict[str, Any]:
        try:
            return _record_out(store.get_decision(decision_id))
        except NotFoundError:
            raise HTTPException(404, "decision not found") from None

    def _approval_out(item: dict[str, Any]) -> dict[str, Any]:
        rec = item["record"]
        call = {"name": rec.tool_name, "arguments": rec.arguments, "call_id": rec.call_id, "run_name": rec.run_name, "session_id": rec.sim_id}
        gates = [{"gate_id": g["gate_id"], "undecidable_reason": g["undecidable_reason"],
                  "undecidable_reason_ko": report.reason_ko(g["undecidable_reason"]) if report is not None else None}
                 for g in rec.gate_results if g["outcome"] == "undecidable"]
        return {**item, "call": call, "gates": gates}

    @operator.get("/v1/approvals", response_model=ApprovalsOut)
    def list_approvals(status: Literal["pending", "approved", "rejected", "expired"] | None = None) -> dict[str, Any]:
        items = [_approval_out(i) for i in store.list_approvals(status)]
        return {"now": store.now(), "items": items}

    @either.get("/v1/approvals/{approval_id}", response_model=ApprovalOut)
    def get_approval(approval_id: str) -> dict[str, Any]:
        try:
            return _approval_out(store.get_approval(approval_id))
        except NotFoundError:
            raise HTTPException(404, "approval not found") from None

    def _decide(approval_id: str, body: DecideIn, approve: bool) -> dict[str, Any]:
        try:
            return _approval_out(store.decide_approval(approval_id, approve=approve, by=body.by, note=body.note))
        except NotFoundError:
            raise HTTPException(404, "approval not found") from None
        except ApprovalStateError as e:
            raise HTTPException(409, str(e)) from None

    @operator.post("/v1/approvals/{approval_id}/approve", response_model=ApprovalOut)
    def approve(approval_id: str, body: DecideIn) -> dict[str, Any]:
        return _decide(approval_id, body, True)

    @operator.post("/v1/approvals/{approval_id}/reject", response_model=ApprovalOut)
    def reject(approval_id: str, body: DecideIn) -> dict[str, Any]:
        return _decide(approval_id, body, False)

    @operator.get("/v1/activity", response_model=ActivityOut)
    def activity(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        return {"items": store.list_activity(limit)}

    for router in (agent, operator, either):
        app.include_router(router)
    if report is not None:
        app.include_router(report_router(report))
    if site_dir is not None:
        app.router.default = SiteFiles(site_dir, app.router.not_found)
    return app
