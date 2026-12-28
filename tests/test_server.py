"""가드 서버(FastAPI) 테스트. 상태 소스는 가짜(읽기 전용 스냅숏)이고 모델을 부르지 않는다."""

import json
import subprocess
import sys

import pytest

from server.app import create_app
from server.config import ServerConfigError, load_settings
from server.store import RECORD_FIELDS, ApprovalStateError, Store
from tests.service_helpers import (
    BASIC_ECONOMY_RES,
    ECONOMY_RES,
    TEST_GATES,
    FailingCaller,
    KeyedClient,
    fake_keys,
    snapshot_caller,
)
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.log import DecisionLog
from tool_call_guard.service import ServiceConfig


def client(caller=None, store=None, **cfg):
    svc = build_airline_service(caller or snapshot_caller(), ServiceConfig(**cfg), gates=TEST_GATES, our_commit="abc")
    return KeyedClient(create_app(svc, store or Store(), keys=fake_keys()))


def body(name="cancel_reservation", rid=ECONOMY_RES, **ctx):
    return {"context": {"run_name": "demo", "session_id": "s1", **ctx}, "call": {"name": name, "arguments": {"reservation_id": rid}, "call_id": "c1"}}


# ---------------------------------------------------------------- /v1/check


def test_check_allow_and_block_are_stored():
    c = client()
    ok = c.post("/v1/check", json=body()).json()
    assert ok["verdict"] == "allow" and ok["checked"] and ok["message"] is None and ok["decision_id"]
    blocked = c.post("/v1/check", json=body(rid=BASIC_ECONOMY_RES)).json()
    assert blocked["verdict"] == "block" and blocked["blocking_gates"] == ["test_no_basic_economy_cancel"]
    assert "How to fix" in blocked["message"]  # 서버 설정 기본값 with_hint
    rec = c.get(f"/v1/decisions/{blocked['decision_id']}").json()
    assert rec["verdict"] == "block" and rec["record"]["source"] == "live" and rec["record"]["condition"] == "service"


def test_request_cannot_choose_guard_behavior():
    c = client()
    for extra in ({"mode": "record"}, {"feedback_level": "block_only"}, {"on_gate_error": "fail_open"}, {"on_unknown_tool": "forward"}):
        r = c.post("/v1/check", json={**body(rid=BASIC_ECONOMY_RES), **extra})
        assert r.status_code == 422
    r = c.post("/v1/check", json={"context": {"run_name": "d", "session_id": "s", "mode": "record"}, "call": {"name": "x"}})
    assert r.status_code == 422


def test_read_call_is_allowed_and_not_stored():
    c = client()
    out = c.post("/v1/check", json=body(name="get_reservation_details")).json()
    assert out["verdict"] == "allow" and not out["checked"] and out["decision_id"] is None
    assert c.get("/v1/decisions").json()["items"] == []


def test_state_unavailable_is_undecidable_allow():
    out = client(FailingCaller()).post("/v1/check", json=body()).json()
    assert out["verdict"] == "allow"
    assert out["undecidable"] == [{"gate_id": "test_no_basic_economy_cancel", "source": "state_unavailable"}]


def test_gate_error_is_blocked_and_logged_without_detail_in_response():
    store = Store()
    c = client(store=store)
    out = c.post("/v1/check", json=body(name="update_reservation_baggages")).json()
    assert out["verdict"] == "block" and out["guard_error"] is True and "boom" not in json.dumps(out)
    [err] = store.list_guard_errors()
    assert "boom" in err["error"] and err["on_gate_error"] == "fail_closed" and err["verdict"] == "block"
    assert out["decision_id"] is None


# ---------------------------------------------------------------- 승인 대기열


def test_approval_queue_flow():
    c = client(approval_tools=["cancel_reservation"])
    out = c.post("/v1/check", json=body()).json()
    assert out["verdict"] == "needs_approval" and out["approval_reasons"] == ["tool"]
    aid = out["approval_id"]
    [pending] = c.get("/v1/approvals", params={"status": "pending"}).json()["items"]
    assert pending["approval_id"] == aid and pending["call"]["name"] == "cancel_reservation"
    done = c.post(f"/v1/approvals/{aid}/approve", json={"by": "operator-kim", "note": "ok"}).json()
    assert done["status"] == "approved" and done["decided_by"] == "operator-kim"
    assert c.post(f"/v1/approvals/{aid}/reject", json={"by": "x"}).status_code == 409  # 한 번만 결정
    assert c.get("/v1/approvals", params={"status": "pending"}).json()["items"] == []
    assert c.post("/v1/approvals/nope/approve", json={"by": "x"}).status_code == 404
    assert c.post(f"/v1/approvals/{aid}/approve", json={"by": ""}).status_code == 422


def test_undecidable_to_approval_is_a_server_setting():
    out = client(FailingCaller(), on_undecidable="needs_approval").post("/v1/check", json=body()).json()
    assert out["verdict"] == "needs_approval" and out["approval_reasons"] == ["undecidable"]


def test_blocked_call_never_enters_approval_queue():
    c = client(approval_tools=["cancel_reservation"])
    out = c.post("/v1/check", json=body(rid=BASIC_ECONOMY_RES)).json()
    assert out["verdict"] == "block" and out["approval_id"] is None
    assert c.get("/v1/approvals").json()["items"] == []


# ---------------------------------------------------------------- 조회


def test_list_decisions_filters_and_pages():
    c = client()
    for i in range(3):
        c.post("/v1/check", json=body(session_id=f"s{i % 2}"))
    assert len(c.get("/v1/decisions", params={"session_id": "s0"}).json()["items"]) == 2
    page = c.get("/v1/decisions", params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["next_after_id"] == page["items"][-1]["id"]
    rest = c.get("/v1/decisions", params={"after_id": page["next_after_id"]}).json()
    assert len(rest["items"]) == 1 and rest["next_after_id"] is None
    assert c.get("/v1/decisions/999").status_code == 404


def test_health_is_only_a_status_and_config_reports_settings():
    c = client(approval_tools=["book_reservation"])
    assert c.get("/health").json() == {"status": "ok"}
    h = c.get("/v1/config").json()
    assert h["state_failure_policy"] == "undecidable" and h["on_gate_error"] == "fail_closed"
    assert h["on_undecidable"] == "allow" and h["approval_tools"] == ["book_reservation"]
    assert set(h["gates"]) == {"test_no_basic_economy_cancel@1", "test_exploding@1"}
    assert set(h) == {"status", "gates", "gate_set_fingerprint", "state_failure_policy", "mode", "feedback_level", "on_gate_error",
                      "on_undecidable", "approval_tools", "on_unknown_tool", "source", "our_commit", "report", "cors_origins", "keys"}
    assert (h["mode"], h["feedback_level"], h["source"], h["our_commit"]) == ("enforce", "with_hint", "live", "abc")
    assert (h["report"], h["cors_origins"], h["keys"]) == (False, [], {"agent": True, "operator": True})


# ---------------------------------------------------------------- 저장소: 단일 형식


def test_store_round_trips_decision_record_exactly(tmp_path):
    c = client(store=(store := Store(tmp_path / "g.sqlite3")))
    c.post("/v1/check", json=body(rid=BASIC_ECONOMY_RES, turn=4))
    [item] = store.list_decisions()
    rec = item["record"]
    # JSONL로 쓰고 읽어도 같은 레코드다 (측정 판정 기록과 형식이 하나)
    log = DecisionLog(tmp_path / "d.jsonl")
    log.append(rec)
    assert log.read() == [rec]
    assert RECORD_FIELDS == list(rec.to_dict())
    store.close()
    assert Store(tmp_path / "g.sqlite3").list_decisions()[0]["record"] == rec  # 파일에 남는다


def test_store_decide_only_once():
    store = Store()
    c = client(store=store, approval_tools=["cancel_reservation"])
    aid = c.post("/v1/check", json=body()).json()["approval_id"]
    store.decide_approval(aid, approve=False, by="a")
    with pytest.raises(ApprovalStateError):
        store.decide_approval(aid, approve=True, by="b")


# ---------------------------------------------------------------- 측정과 섞이지 않는다


def test_service_records_are_refused_by_measurement_summary():
    from eval.guard_stats import GuardStatsError, guard_stats
    from eval.records import load_results
    from tests.test_guard_stats import FIXTURE

    store = Store()
    client(store=store).post("/v1/check", json=body())
    records = [i["record"] for i in store.list_decisions()]
    with pytest.raises(GuardStatsError, match="측정 기록이 아니다"):
        guard_stats(load_results(FIXTURE), records, condition="A")


# ---------------------------------------------------------------- 설정, 바인드, 모델 호출 없음


def test_default_bind_is_loopback_and_unknown_settings_are_errors(tmp_path):
    cfg = tmp_path / "s.json"
    cfg.write_text(json.dumps({"state_snapshot": "db.json"}), encoding="utf-8")
    s = load_settings(cfg)
    assert s.host == "127.0.0.1" and s.service.on_gate_error.value == "fail_closed"
    for unknown in ("feedbak_level", "allow_non_loopback", "agent_key", "TCG_OPERATOR_KEY"):
        cfg.write_text(json.dumps({"state_snapshot": "db.json", unknown: True}), encoding="utf-8")
        with pytest.raises(ServerConfigError, match=f"모르는.*{unknown}"):
            load_settings(cfg)


def test_server_imports_no_model_client_and_no_tau2():
    """모델 클라이언트도, .env 파일을 읽는 dotenv도 올라오지 않는다. 앱을 만든 뒤에 본다."""
    code = (
        "import sys; sys.path[:0]=['src']; import uvicorn, server.app, server.__main__, server.config, tool_call_guard.airline.service as s; "
        "from server.store import Store; from tool_call_guard.service import ServiceConfig; "
        "server.app.create_app(s.build_airline_service(s.SnapshotToolCaller({}), ServiceConfig()), Store()); "
        "print(sorted(m for m in ('litellm', 'tau2', 'openai', 'anthropic', 'dotenv') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


# ---------------------------------------------------------------- 모르는 도구


def test_unknown_tool_is_blocked_and_logged_separately():
    store = Store()
    c = client(store=store)
    out = c.post("/v1/check", json=body(name="delete_user_account")).json()
    assert out["verdict"] == "block" and out["unknown_tool"] is True and not out["checked"]
    assert out["decision_id"] is None and "not on the guard's list" in out["message"]
    [row] = store.list_unknown_tool_calls()
    assert (row["tool_name"], row["on_unknown_tool"], row["verdict"]) == ("delete_user_account", "block", "block")
    assert store.list_decisions() == []


def test_unknown_tool_forward_is_a_server_setting():
    store = Store()
    out = client(store=store, on_unknown_tool="forward").post("/v1/check", json=body(name="delete_user_account")).json()
    assert out["verdict"] == "allow" and out["unknown_tool"] is True
    assert store.list_unknown_tool_calls()[0]["verdict"] == "allow"
    assert client().get("/v1/config").json()["on_unknown_tool"] == "block"
