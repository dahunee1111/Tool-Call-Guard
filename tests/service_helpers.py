"""가드 서버·프록시 테스트의 공용 도구: 상태를 실제로 읽는 테스트 게이트와 가짜 상태 소스.

상태 소스는 τ²-bench 항공 db.json을 읽기 전용 스냅숏으로 쓴다 (SnapshotToolCaller).
"""

import functools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from server.auth import Keys
from tool_call_guard.airline.service import SnapshotToolCaller, build_airline_service
from tool_call_guard.core import GateResult, ToolCall
from tool_call_guard.service import CheckRequestContext, ServiceConfig

DB_PATH = Path(__file__).resolve().parents[1] / "external" / "tau2-bench" / "data" / "tau2" / "domains" / "airline" / "db.json"
BASIC_ECONOMY_RES = "1OWO6T"  # cabin basic_economy
ECONOMY_RES = "VAAOXJ"  # cabin economy
BUSINESS_RES = "4WQ150"  # cabin business, 구간 모두 available: 실제 게이트 묶음이 취소를 허용한다


# 테스트에만 쓰는 가짜 키
AGENT_KEY = "agent-" + "x" * 40
OPERATOR_KEY = "operator-" + "y" * 40


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def fake_keys() -> Keys:
    return Keys(agent=AGENT_KEY, operator=OPERATOR_KEY)


class KeyedClient(TestClient):
    """키를 붙여 보내는 클라이언트: 판정 요청에는 agent 키, 나머지에는 operator 키. 키 확인은 test_auth.py가 본다."""

    def request(self, method, url, **kwargs):
        kwargs["headers"] = {**bearer(AGENT_KEY if url == "/v1/check" else OPERATOR_KEY), **(kwargs.get("headers") or {})}
        return super().request(method, url, **kwargs)


class Clock:
    """손으로 돌리는 시계."""

    def __init__(self):
        self.time = datetime(2026, 12, 29, 9, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.time

    def advance(self, seconds):
        self.time += timedelta(seconds=seconds)


def assert_consistent(store) -> None:
    """기록마다 events 줄이 정확히 하나이고(재판정 기록만 0), 줄마다 기록이 있고, 승인 상태와 처리 결과가 맞는다."""
    events = store._read("SELECT * FROM events ORDER BY seq")
    rechecks = {r[0] for r in store._read("SELECT recheck_decision_id FROM approvals WHERE recheck_decision_id IS NOT NULL")}
    for kind, table in (("decision", "decisions"), ("unknown_tool", "unknown_tool_calls"), ("guard_error", "guard_errors")):
        ids = [r[0] for r in store._read(f"SELECT id FROM {table} ORDER BY id")]
        assert sorted(e["ref_id"] for e in events if e["kind"] == kind) == [i for i in ids if kind != "decision" or i not in rechecks]
    approvals = {r["decision_id"]: r["status"] for r in store._read("SELECT * FROM approvals")}
    decided = {e["ref_id"]: e for e in events if e["kind"] == "decision"}
    assert approvals.keys() <= decided.keys()
    for decision_id, e in decided.items():
        status = approvals.get(decision_id)
        if status is None:
            assert e["outcome"] in (None, "executed", "upstream_error", "not_executed")
        elif status == "approved":
            assert e["outcome"] in ((None,) if e["executor"] == "caller" else (None, "waiting", "executed", "upstream_error", "recheck_blocked"))
        else:
            assert e["outcome"] == {"pending": "waiting", "rejected": "rejected", "expired": "expired"}[status]


def load_db() -> dict:
    return json.loads(DB_PATH.read_text(encoding="utf-8"))


class NoBasicEconomyCancel:
    """테스트 전용 게이트: 예약을 읽어 basic_economy면 취소를 막는다. 예약이 없으면 판정 불가(게이트 출처)."""

    gate_id = "test_no_basic_economy_cancel"
    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("test",)

    def check(self, call, state):
        res = state.get_reservation(call.arguments["reservation_id"])
        if res is None:
            return GateResult.undecidable(self.gate_id, self.rule_refs, why="reservation not found")
        if res.cabin == "basic_economy":
            return GateResult.block(self.gate_id, self.rule_refs, reason="Basic economy cannot be cancelled (test).",
                                    hint="Offer another option (test).")
        return GateResult.allow(self.gate_id, self.rule_refs)


class Exploding:
    """테스트 전용 게이트: 항상 예외 (게이트 버그 흉내)."""

    gate_id = "test_exploding"
    version = 1
    tool_names = frozenset({"update_reservation_baggages"})
    rule_refs = ("test",)

    def check(self, call, state):
        raise RuntimeError("boom")


class FailingCaller:
    """원격 데이터 소스 장애 흉내: 모든 읽기가 실패한다."""

    def __call__(self, name, arguments):
        raise ConnectionError("upstream down")


def snapshot_caller() -> SnapshotToolCaller:
    return SnapshotToolCaller(load_db())


TEST_GATES = (NoBasicEconomyCancel(), Exploding())


# 판정 결과의 종류 → (도구, 예약, 판정 설정). 저장소 테스트가 실제 판정 서비스의 결과를 쓴다
CALLS = {
    "allow": ("cancel_reservation", ECONOMY_RES, {}),
    "block": ("cancel_reservation", BASIC_ECONOMY_RES, {}),
    "record": ("cancel_reservation", BASIC_ECONOMY_RES, {"mode": "record"}),
    "approval": ("cancel_reservation", ECONOMY_RES, {"approval_tools": ["cancel_reservation"]}),
    "error": ("update_reservation_baggages", ECONOMY_RES, {}),
    "error open": ("update_reservation_baggages", ECONOMY_RES, {"on_gate_error": "fail_open"}),
    "unknown": ("delete_user_account", ECONOMY_RES, {}),
    "unknown forward": ("delete_user_account", ECONOMY_RES, {"on_unknown_tool": "forward"}),
    "read": ("get_reservation_details", ECONOMY_RES, {}),
}


@functools.cache
def checked(kind: str):
    """(호출, 맥락, 판정 결과, 설정). Store.record_call의 앞쪽 인자 넷이다."""
    name, rid, cfg = CALLS[kind]
    call = ToolCall(name, {"reservation_id": rid, "bags": [{"count": 1}]}, "c1")
    context = CheckRequestContext("demo", "s1")
    config = ServiceConfig(**cfg)
    service = build_airline_service(snapshot_caller(), config, gates=TEST_GATES, our_commit="abc")
    return call, context, service.check(call, context), config
