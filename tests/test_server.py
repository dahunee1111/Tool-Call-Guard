"""가드 서버(FastAPI) 테스트. 상태 소스는 가짜(읽기 전용 스냅숏)이고 모델을 부르지 않는다."""

import json
import subprocess
import sys

import pytest

from server.app import create_app
from server.config import RESULTS_DEFAULT, ServerConfigError, load_settings
from server.airline import airline_gate_infos
from server.report import build_report
from server.store import RECORD_FIELDS, ApprovalStateError, Store
from tests.service_helpers import (
    BASIC_ECONOMY_RES,
    ECONOMY_RES,
    TEST_GATES,
    Clock,
    FailingCaller,
    KeyedClient,
    assert_consistent,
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


def timed_client(timeout=50, report=None, gates=TEST_GATES, **cfg):
    store = Store(clock=(clock := Clock()))
    cfg.setdefault("approval_tools", ["cancel_reservation"])
    svc = build_airline_service(snapshot_caller(), ServiceConfig(**cfg), gates=gates, our_commit="abc")
    return KeyedClient(create_app(svc, store, report, keys=fake_keys(), approval_timeout=timeout)), store, clock


def test_approval_expires_in_the_server():
    c, store, clock = timed_client(timeout=10)
    first, second = (c.post("/v1/check", json=body()).json() for _ in range(2))
    assert first["approval_expires_at"] == "2026-12-29T09:00:10.000+00:00"
    listed = c.get("/v1/approvals").json()
    assert listed["now"] == "2026-12-29T09:00:00.000+00:00" and [i["approval_id"] for i in listed["items"]] == [first["approval_id"], second["approval_id"]]
    assert {(i["expires_at"], i["recheck_decision_id"]) for i in listed["items"]} == {(first["approval_expires_at"], None)}
    clock.advance(9.999)
    assert c.post(f"/v1/approvals/{first['approval_id']}/approve", json={"by": "x"}).json()["status"] == "approved"
    clock.advance(0.001)
    for action in ("approve", "reject"):
        assert c.post(f"/v1/approvals/{second['approval_id']}/{action}", json={"by": "x"}).status_code == 409
    late = c.get(f"/v1/approvals/{second['approval_id']}").json()
    assert (late["status"], late["decided_by"]) == ("expired", None)
    assert [i["outcome"] for i in c.get("/v1/activity").json()["items"]] == [None, "expired"]
    assert_consistent(store)


def test_reading_alone_expires():
    for path in ("/v1/approvals", "/v1/approvals/{}", "/v1/activity"):
        c, store, clock = timed_client()
        aid = c.post("/v1/check", json=body()).json()["approval_id"]
        clock.advance(50)
        assert "expired" in c.get(path.format(aid)).text, path
        assert [r["status"] for r in store._read("SELECT status FROM approvals")] == ["expired"]
        assert_consistent(store)


def test_approval_item_shape_and_korean_reasons():
    report = build_report(RESULTS_DEFAULT, airline_gate_infos())
    for given in (report, None):
        c, _, _ = timed_client(report=given, gates=None, approval_tools=[], on_undecidable="needs_approval")
        out = c.post("/v1/check", json=body(rid="Z7GOZK")).json()  # 시연 순서의 3번: 취소 사유를 게이트가 모른다
        assert out["approval_reasons"] == ["undecidable"]
        [item] = c.get("/v1/approvals").json()["items"]
        assert item == c.get(f"/v1/approvals/{out['approval_id']}").json()
        [gate] = item["gates"]
        assert gate["gate_id"] == "cancel_eligibility" and gate["undecidable_reason"]
        assert gate["undecidable_reason_ko"] == (report.reason_ko(gate["undecidable_reason"]) if given else None)
        assert report.reason_ko(gate["undecidable_reason"])
        assert item["call"] == {"name": "cancel_reservation", "arguments": {"reservation_id": "Z7GOZK"}, "call_id": "c1",
                                "run_name": "demo", "session_id": "s1"}
        done = c.post(f"/v1/approvals/{out['approval_id']}/reject", json={"by": "kim"}).json()
        assert done == {**item, "status": "rejected", "decided_by": "kim", "decided_at": "2026-12-29T09:00:00.000+00:00"}


def test_activity_mixes_the_three_records_in_order():
    c, store, _ = timed_client()
    sent = [body(), body(rid=BASIC_ECONOMY_RES), body(name="update_reservation_baggages"), body(name="delete_user_account"),
            body(name="get_reservation_details"), body(rid=BASIC_ECONOMY_RES)]
    answers = [c.post("/v1/check", json=b).json() for b in sent]
    assert [a["approval_expires_at"] is not None for a in answers] == [True, False, False, False, False, False]
    r = c.get("/v1/activity")
    items = r.json()["items"]
    assert [(i["kind"], i["verdict"], i["outcome"]) for i in items] == [
        ("decision", "needs_approval", "waiting"), ("decision", "block", None), ("guard_error", "block", None),
        ("unknown_tool", "block", None), ("decision", "block", None)]  # 읽기 호출은 없다. HTTP 호출의 실행 여부는 모른다
    assert {i["executor"] for i in items} == {"caller"} and [i["seq"] for i in items] == sorted(i["seq"] for i in items)
    assert items[0]["approval_id"] == answers[0]["approval_id"] and items[1]["approval_id"] is None
    assert items[1]["gates"] == [{"gate_id": "test_no_basic_economy_cancel", "outcome": "block"}] and items[2]["gates"] == []
    assert items[3]["tool"] == "delete_user_account" and items[3]["arguments"] == {"reservation_id": ECONOMY_RES}
    assert set(items[2]) == {"seq", "kind", "tool", "arguments", "verdict", "gates", "outcome", "executor", "approval_id", "recorded_at"}
    assert "boom" not in r.text and "Traceback" not in r.text and "boom" in store.list_guard_errors()[0]["detail"]
    assert c.get("/v1/activity", params={"limit": 2}).json()["items"] == items[-2:]
    assert [c.get("/v1/activity", params={"limit": n}).status_code for n in (0, 1, 200, 201)] == [422, 200, 200, 422]
    assert_consistent(store)


def test_openapi_describes_the_operator_responses():
    api = client().get("/openapi.json").json()
    shapes = {("/v1/check", "post"): "CheckOut", ("/v1/approvals", "get"): "ApprovalsOut", ("/v1/approvals/{approval_id}", "get"): "ApprovalOut",
              ("/v1/approvals/{approval_id}/approve", "post"): "ApprovalOut", ("/v1/approvals/{approval_id}/reject", "post"): "ApprovalOut",
              ("/v1/activity", "get"): "ActivityOut", ("/v1/decisions", "get"): "DecisionsOut", ("/v1/decisions/{decision_id}", "get"): "DecisionOut"}
    for (path, method), model in shapes.items():
        schema = api["paths"][path][method]["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema == {"$ref": f"#/components/schemas/{model}"}, path


def test_approval_timeout_setting(tmp_path):
    cfg = tmp_path / "s.json"
    for good in (1, 3600, 2.5):
        cfg.write_text(json.dumps({"state_snapshot": "db.json", "approval_timeout": good}), encoding="utf-8")
        assert load_settings(cfg).approval_timeout == good
    for bad in (0, 0.5, 3601, "50", None, True):
        cfg.write_text(json.dumps({"state_snapshot": "db.json", "approval_timeout": bad}), encoding="utf-8")
        with pytest.raises(ServerConfigError, match="approval_timeout"):
            load_settings(cfg)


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
                      "on_undecidable", "approval_tools", "on_unknown_tool", "source", "our_commit", "report", "cors_origins",
                      "approval_timeout", "keys"}
    assert (h["mode"], h["feedback_level"], h["source"], h["our_commit"]) == ("enforce", "with_hint", "live", "abc")
    assert h["approval_timeout"] == 50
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
