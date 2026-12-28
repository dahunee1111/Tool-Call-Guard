"""MCP 프록시 테스트. 가짜 upstream(같은 프로세스의 MCP 서버)을 쓰고 모델을 부르지 않는다.

연결: 테스트 Client → 프록시 Server → upstream Client → 가짜 upstream Server.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import anyio
import mcp.types as types
import pytest
from mcp import Client, StdioServerParameters

from proxy.airline_upstream import UpstreamResultError, interpret
from proxy.bridge import sync_caller
from proxy.config import ProxyConfigError, load_settings
from proxy.airline import build_airline_proxy
from proxy.proxy import APPROVAL_UNAVAILABLE_TEXT, ProxyConfig, StoreRecorder
from server.store import Store
from tests.proxy_helpers import FakeAirlineUpstream, MemoryRecorder, SleepGate
from tests.service_helpers import BASIC_ECONOMY_RES, BUSINESS_RES, ECONOMY_RES, Exploding, NoBasicEconomyCancel, assert_consistent, load_db
from tool_call_guard.airline.tool_backed import NotFound, ToolBackedAirlineState
from tool_call_guard.core import StateUnavailable
from tool_call_guard.service import GUARD_ERROR_TEXT, ServiceConfig

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 10  # 어떤 테스트도 이 시간 안에 끝나야 한다 (멈춤 방지)


def run_proxy(scenario, *, upstream=None, gates=None, recorder=None, wrap=lambda client: client, read_timeout=0.5, check_timeout=3.0, **service_cfg):
    """프록시를 띄우고 scenario(client)를 돌린다. (결과, upstream, recorder)를 돌려준다."""
    up = upstream or FakeAirlineUpstream(load_db())
    rec = recorder or MemoryRecorder()
    gates = (NoBasicEconomyCancel(), Exploding()) if gates is None else gates

    async def main():
        with anyio.fail_after(LIMIT):
            async with Client(up.server()) as up_client:
                proxy = build_airline_proxy(
                    wrap(up_client), ServiceConfig(**service_cfg),
                    ProxyConfig("proxy_test", "sess-1", read_timeout=read_timeout, check_timeout=check_timeout),
                    rec, gates=gates,
                )
                async with Client(proxy.server()) as client:
                    return await scenario(client)

    return anyio.run(main), up, rec


def call(name, **args):
    async def scenario(client):
        return await client.call_tool(name, args)
    return scenario


def text(result):
    return result.content[0].text


# ---------------------------------------------------------------- 전달과 기록


def test_list_tools_is_forwarded():
    async def scenario(client):
        return [t.name for t in (await client.list_tools()).tools]
    names, _, _ = run_proxy(scenario)
    assert "cancel_reservation" in names and "get_reservation_details" in names


def test_allowed_write_reads_state_from_upstream_then_is_forwarded():
    result, up, rec = run_proxy(call("cancel_reservation", reservation_id=ECONOMY_RES))
    assert not result.is_error and json.loads(text(result)) == {"ok": "cancel_reservation"}
    assert [n for n, _ in up.calls] == ["get_reservation_details", "cancel_reservation"]  # 게이트가 실제로 upstream에서 읽었다
    [(record, verdict)] = rec.decisions
    assert verdict == "allow" and record.source == "live" and record.condition == "service"
    assert record.state_reads == [{"method": "get_reservation", "key": [ECONOMY_RES], "found": True}]
    assert record.sim_id == "sess-1" and record.call_id is not None


def test_read_call_passes_through_unchecked():
    result, up, rec = run_proxy(call("get_reservation_details", reservation_id=ECONOMY_RES))
    assert not result.is_error and json.loads(text(result))["reservation_id"] == ECONOMY_RES
    assert len(up.calls) == 1 and rec.decisions == []


def test_record_mode_forwards_and_records_would_block():
    result, up, rec = run_proxy(call("cancel_reservation", reservation_id=BASIC_ECONOMY_RES), mode="record")
    assert not result.is_error and up.writes() == ["cancel_reservation"]
    assert rec.decisions[0][0].would_block and not rec.decisions[0][0].enforced


# ---------------------------------------------------------------- 막힌 쓰기는 upstream에 도달하지 않는다 (세 경우)


def test_gate_block_never_reaches_upstream():
    result, up, rec = run_proxy(call("cancel_reservation", reservation_id=BASIC_ECONOMY_RES), feedback_level="with_reason")
    assert result.is_error and "Reason:" in text(result)
    assert up.writes() == [] and [n for n, _ in up.calls] == ["get_reservation_details"]
    assert rec.decisions[0][1] == "block"


def test_gate_exception_fail_closed_never_reaches_upstream():
    result, up, rec = run_proxy(call("update_reservation_baggages", reservation_id=ECONOMY_RES))
    assert result.is_error and text(result) == GUARD_ERROR_TEXT and "boom" not in text(result)
    assert up.writes() == []
    assert rec.decisions == [] and "boom" in rec.errors[0]["error"] and rec.errors[0]["verdict"] == "block"


def test_check_timeout_fail_closed_and_abandoned_thread_leaves_no_record():
    gate = SleepGate(1.5)
    t0 = time.monotonic()
    result, up, rec = run_proxy(call("update_reservation_passengers", reservation_id=ECONOMY_RES),
                                gates=(gate,), read_timeout=0.1, check_timeout=0.4)
    elapsed = time.monotonic() - t0
    assert result.is_error and text(result) == GUARD_ERROR_TEXT
    assert elapsed < 1.4, elapsed  # 게이트가 끝나기(1.5초) 전에 응답했다
    assert not gate.finished.is_set()
    assert up.writes() == []
    assert rec.decisions == [] and len(rec.errors) == 1 and rec.errors[0]["error"].startswith("CheckTimeout")
    # 버린 스레드가 끝난 뒤에도 기록이 늘지 않는다
    assert gate.finished.wait(LIMIT)
    time.sleep(0.2)
    assert rec.decisions == [] and len(rec.errors) == 1


def test_needs_approval_is_not_forwarded():
    result, up, _ = run_proxy(call("cancel_reservation", reservation_id=ECONOMY_RES), approval_tools={"cancel_reservation"})
    assert result.is_error and text(result) == APPROVAL_UNAVAILABLE_TEXT and up.writes() == []


def test_unknown_tool_is_blocked_before_upstream_by_default():
    result, up, rec = run_proxy(call("delete_user_account", user_id="u_1"))
    assert result.is_error and "not on the guard's list" in text(result)
    assert up.calls == [] and rec.decisions == []
    assert rec.unknown[0]["tool_name"] == "delete_user_account" and rec.unknown[0]["verdict"] == "block"


def test_unknown_tool_forward_setting_reaches_upstream_and_is_logged():
    result, up, rec = run_proxy(call("delete_user_account", user_id="u_1"), on_unknown_tool="forward")
    assert not result.is_error and up.writes() == ["delete_user_account"]
    assert rec.unknown[0]["verdict"] == "allow" and rec.decisions == []


# ---------------------------------------------------------------- 처리 결과 (docs/design-site.md 결정 11 보충의 표, 프록시 줄)


class BrokenPipe:
    """쓰기를 보내다가 연결이 끊긴 upstream 흉내: 실행됐는지 알 수 없다."""

    def __init__(self, client):
        self.client = client

    async def call_tool(self, name, arguments):
        if name == "cancel_reservation":
            raise ConnectionError("lost")
        return await self.client.call_tool(name, arguments)


CANCEL, BAGGAGE, UNKNOWN = "cancel_reservation", "update_reservation_baggages", "delete_user_account"


@pytest.mark.parametrize(("tool", "rid", "cfg", "up", "kind", "verdict", "outcome"), [
    (CANCEL, ECONOMY_RES, {}, {}, "decision", "allow", "executed"),
    (CANCEL, ECONOMY_RES, {}, {"write_error": "Error: no"}, "decision", "allow", "upstream_error"),
    (CANCEL, BASIC_ECONOMY_RES, {"mode": "record"}, {}, "decision", "allow", "executed"),
    (UNKNOWN, ECONOMY_RES, {"on_unknown_tool": "forward"}, {}, "unknown_tool", "allow", "executed"),
    (BAGGAGE, ECONOMY_RES, {"on_gate_error": "fail_open"}, {}, "guard_error", "allow", "executed"),
    (CANCEL, BASIC_ECONOMY_RES, {}, {}, "decision", "block", "not_executed"),
    (UNKNOWN, ECONOMY_RES, {}, {}, "unknown_tool", "block", "not_executed"),
    (BAGGAGE, ECONOMY_RES, {}, {}, "guard_error", "block", "not_executed"),
    (CANCEL, ECONOMY_RES, {"approval_tools": {CANCEL}}, {}, "decision", "needs_approval", "not_executed"),
])
def test_outcome_of_every_proxied_call(tool, rid, cfg, up, kind, verdict, outcome):
    store = Store()
    _, upstream, _ = run_proxy(call(tool, reservation_id=rid), upstream=FakeAirlineUpstream(load_db(), **up), recorder=StoreRecorder(store), **cfg)
    [event] = store.list_activity(10)
    assert (event["kind"], event["verdict"], event["outcome"], event["executor"]) == (kind, verdict, outcome, "proxy")
    assert upstream.writes() == ([] if outcome == "not_executed" else [tool])
    assert store.list_approvals() == []  # 프록시의 승인 대기는 아직 없다
    assert_consistent(store)


def test_outcome_is_unknown_when_the_upstream_call_fails():
    store = Store()

    async def scenario(client):
        with pytest.raises(Exception):
            result = await client.call_tool(CANCEL, {"reservation_id": ECONOMY_RES})
            raise AssertionError(result) if not result.is_error else RuntimeError("오류로 답했다")

    run_proxy(scenario, recorder=StoreRecorder(store), wrap=BrokenPipe)
    [event] = store.list_activity(10)
    assert (event["verdict"], event["outcome"]) == ("allow", None)


def test_read_calls_leave_no_event_and_failed_result_record_keeps_the_answer(caplog):
    class Forgetful(StoreRecorder):
        def result(self, seq, result):
            raise OSError("disk full")

    store = Store()
    run_proxy(call("get_reservation_details", reservation_id=ECONOMY_RES), recorder=StoreRecorder(store))
    assert store.list_activity(10) == []
    answer, up, _ = run_proxy(call(CANCEL, reservation_id=ECONOMY_RES), recorder=Forgetful(store))
    assert not answer.is_error and up.writes() == [CANCEL]  # 실행된 쓰기를 실패로 알리면 에이전트가 다시 보낼 수 있다
    assert store.list_activity(10)[0]["outcome"] is None and "처리 결과를 기록하지 못했다" in caplog.text


# ---------------------------------------------------------------- 읽기 실패와 멈춤 없음


def test_hanging_upstream_read_times_out_to_undecidable_within_limit():
    up = FakeAirlineUpstream(load_db(), hang_reads=True)
    t0 = time.monotonic()
    result, up, rec = run_proxy(call("cancel_reservation", reservation_id=ECONOMY_RES), upstream=up, read_timeout=0.3)
    assert time.monotonic() - t0 < LIMIT
    [(record, verdict)] = rec.decisions
    assert verdict == "allow" and record.gate_results[0]["undecidable_source"] == "state_unavailable"
    assert not result.is_error  # 판정 불가 기본값: 허용 (on_undecidable=allow)


def test_hanging_read_with_needs_approval_is_not_forwarded():
    up = FakeAirlineUpstream(load_db(), hang_reads=True)
    result, up, _ = run_proxy(call("cancel_reservation", reservation_id=ECONOMY_RES), upstream=up,
                              read_timeout=0.3, on_undecidable="needs_approval")
    assert result.is_error and up.writes() == []


def test_vague_not_found_error_is_state_unavailable_not_missing():
    up = FakeAirlineUpstream(load_db(), read_errors={"get_reservation_details": "connection not found"})
    _, _, rec = run_proxy(call("cancel_reservation", reservation_id=ECONOMY_RES), upstream=up)
    assert rec.decisions[0][0].gate_results[0]["undecidable_source"] == "state_unavailable"


def test_real_not_found_reaches_gate_as_missing():
    _, _, rec = run_proxy(call("cancel_reservation", reservation_id="NOPE00"))
    [(record, _)] = rec.decisions
    assert record.gate_results[0]["undecidable_source"] == "gate"  # 게이트가 "예약 없음"을 보고 스스로 판정 불가
    assert record.state_reads == [{"method": "get_reservation", "key": ["NOPE00"], "found": False}]


def test_sync_caller_on_event_loop_thread_raises_instead_of_hanging():
    async def read(name, args):
        return {}

    async def main():
        with anyio.fail_after(LIMIT):
            caller = sync_caller(read, read_timeout=1)
            with pytest.raises(RuntimeError):
                caller("get_user_details", {"user_id": "u"})

    anyio.run(main)


# ---------------------------------------------------------------- 결과 해석 (항공 upstream 전용 어댑터)


def res(text_, error=False, structured=None):
    return types.CallToolResult(content=[types.TextContent(type="text", text=text_)], is_error=error, structured_content=structured)


RES_ARGS = {"reservation_id": ECONOMY_RES}


@pytest.mark.parametrize("name,args,body", [
    ("get_reservation_details", RES_ARGS, f"Reservation {ECONOMY_RES} not found"),
    ("get_reservation_details", RES_ARGS, f"Error: Reservation {ECONOMY_RES} not found"),
    ("get_user_details", {"user_id": "u_1"}, "Error: User u_1 not found"),
    ("get_flight_status", {"flight_number": "HAT001", "date": "2024-05-01"}, "Error: Flight HAT001 not found"),
    ("get_flight_status", {"flight_number": "HAT001", "date": "2024-05-01"}, "Error: Flight HAT001 not found on date 2024-05-01"),
])
def test_interpret_not_found_only_for_exact_tau2_sentences(name, args, body):
    with pytest.raises(NotFound):
        interpret(name, args, res(body, error=True))


@pytest.mark.parametrize("name,args,body", [
    ("get_reservation_details", RES_ARGS, "connection not found"),
    ("get_reservation_details", RES_ARGS, "Error: Reservation OTHER1 not found"),  # 다른 예약
    ("get_reservation_details", RES_ARGS, f"Error: Reservation {ECONOMY_RES} not found; retry later"),
    ("get_reservation_details", RES_ARGS, f"User {ECONOMY_RES} not found"),  # 다른 도구의 문장
    ("get_reservation_details", RES_ARGS, "Error: database timeout"),
    ("get_flight_status", {"flight_number": "HAT001", "date": "2024-05-01"}, "Error: Flight HAT001 not found on date 2024-05-02"),
])
def test_interpret_other_errors_are_unavailable(name, args, body):
    with pytest.raises(UpstreamResultError):
        interpret(name, args, res(body, error=True))


def test_interpret_success_and_unreadable_results():
    db = load_db()
    good = db["reservations"][ECONOMY_RES]
    assert interpret("get_reservation_details", RES_ARGS, res(json.dumps(good)))["cabin"] == "economy"
    assert interpret("get_reservation_details", RES_ARGS, res("ignored", structured=good))["cabin"] == "economy"
    missing = {k: v for k, v in good.items() if k != "cabin"}
    for bad in ("not json", "[1, 2]", json.dumps(missing)):
        with pytest.raises(UpstreamResultError):
            interpret("get_reservation_details", RES_ARGS, res(bad))
    fs = {"flight_number": "HAT001", "date": "2024-05-01"}
    assert interpret("get_flight_status", fs, res("landed")) == "landed"
    assert interpret("get_flight_status", fs, res('"on time"')) == "on time"
    assert interpret("get_flight_status", fs, res("x", structured={"result": "delayed"})) == "delayed"
    with pytest.raises(UpstreamResultError):
        interpret("get_flight_status", fs, res("teleported"))


def test_connection_not_found_becomes_state_unavailable_in_state_reader():
    def caller(name, args):
        return interpret(name, args, res("connection not found", error=True))

    with pytest.raises(StateUnavailable):
        ToolBackedAirlineState(caller).get_reservation(ECONOMY_RES)


# ---------------------------------------------------------------- 설정, 실제 실행, 측정과 분리


def test_proxy_settings(tmp_path):
    cfg = tmp_path / "p.json"
    cfg.write_text(json.dumps({"run_name": "d", "upstream": {"command": "x"}, "mode": "record"}), encoding="utf-8")
    s = load_settings(cfg)
    assert s.service.mode.value == "record" and s.service.on_gate_error.value == "fail_closed"
    assert s.service.on_unknown_tool.value == "block"
    assert (s.proxy.read_timeout, s.proxy.check_timeout) == (5.0, 15.0)
    for bad in ({"run_name": "d"}, {"run_name": "d", "upstream": {"command": "x"}, "feedbak": 1},
                {"run_name": "d", "upstream": {"command": "x"}, "read_timeout": 20},
                {"run_name": "d", "upstream": {"command": "x"}, "on_unknown_tool": "maybe"}):
        cfg.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ProxyConfigError):
            load_settings(cfg)


def test_proxy_process_over_stdio_with_stdio_upstream(tmp_path):
    """python -m proxy를 실제로 띄운다: 에이전트 쪽 stdio ↔ 프록시 ↔ stdio upstream(가짜). 기록은 SQLite."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]), "PYTHONUTF8": "1"}
    db_path = tmp_path / "proxy.sqlite3"
    cfg = tmp_path / "proxy.json"
    cfg.write_text(json.dumps({
        "run_name": "stdio_test", "db_path": str(db_path),
        "upstream": {"command": sys.executable, "args": ["-m", "tests.fake_upstream_stdio"], "cwd": str(ROOT), "env": env},
    }), encoding="utf-8")

    async def main():
        with anyio.fail_after(60):
            params = StdioServerParameters(command=sys.executable, args=["-m", "proxy", "--config", str(cfg)], cwd=str(ROOT), env=env)
            async with Client(params) as client:
                names = [t.name for t in (await client.list_tools()).tools]
                # 실제 게이트 묶음(ALL_GATES)을 쓰므로 허용되는 예약을 쓴다. VAAOXJ는 X4가 막는다.
                result = await client.call_tool("cancel_reservation", {"reservation_id": BUSINESS_RES})
                return names, result

    names, result = anyio.run(main)
    assert "cancel_reservation" in names
    assert not result.is_error and json.loads(text(result)) == {"ok": "cancel_reservation"}
    store = Store(db_path)
    [item] = store.list_decisions()
    [event] = store.list_activity(10)
    assert (event["executor"], event["outcome"]) == ("proxy", "executed")
    assert_consistent(store)
    store.close()
    assert item["verdict"] == "allow" and item["record"].source == "live" and item["record"].run_name == "stdio_test"


def test_measurement_loop_does_not_import_proxy_or_mcp():
    code = ("import sys; sys.path[:0]=['src']; import agents.graph, agents.tau2_agent; "
            "print(sorted(m for m in ('proxy', 'mcp', 'tool_call_guard.service') if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout.strip() == "[]"


def test_repo_commit_does_not_depend_on_working_directory(tmp_path):
    code = "import sys; sys.path[:0]=[sys.argv[1]]; from tool_call_guard.provenance import repo_commit; print(repo_commit())"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}  # UTF-8 모드가 아니어도 (git이 한글 경로를 돌려준다)
    out = subprocess.run([sys.executable, "-c", code, str(ROOT / "src")], capture_output=True, text=True, check=True, cwd=tmp_path, env=env)
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert out.stdout.strip() == head

    from tool_call_guard.provenance import repo_commit
    assert repo_commit(tmp_path) is None  # 저장소가 아니면 None
    assert repo_commit(ROOT / "src") is None  # 저장소 최상위가 아니면 바깥 저장소의 커밋을 남기지 않는다
