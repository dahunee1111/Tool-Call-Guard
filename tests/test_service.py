"""판정 서비스(GuardService) 테스트. 가드 서버와 MCP 프록시가 같이 쓴다."""

import json

import pytest

from tests.service_helpers import (
    BASIC_ECONOMY_RES, ECONOMY_RES, TEST_GATES, FailingCaller, snapshot_caller,
)
from tool_call_guard.airline.service import SnapshotToolCaller, build_airline_service
from tool_call_guard.airline.tool_backed import NotFound
from tool_call_guard.core import GateRegistry, Mode, StateFailurePolicy, ToolCall
from tool_call_guard.feedback import BLOCKED_TEXT, FeedbackLevel
from tool_call_guard.log import DecisionRecordError, RunContext
from tool_call_guard.service import (
    GUARD_ERROR_TEXT, UNKNOWN_TOOL_TEXT, CheckRequestContext, GuardService, OnGateError, OnUndecidable, ServiceConfig,
    ServiceConfigError, Verdict,
)

CTX = CheckRequestContext("live_run", "session-1", turn=2)


def service(caller=None, **cfg):
    return build_airline_service(caller or snapshot_caller(), ServiceConfig(**cfg), gates=TEST_GATES, our_commit="abc")


def cancel(rid, call_id="c1"):
    return ToolCall("cancel_reservation", {"reservation_id": rid}, call_id)


# ---------------------------------------------------------------- 허용, 차단, 읽기 호출


def test_allow_reads_state_and_records_as_live_service():
    out = service().check(cancel(ECONOMY_RES), CTX)
    assert out.verdict is Verdict.ALLOW and out.checked
    rec = out.record
    assert (rec.source, rec.condition, rec.run_name, rec.sim_id, rec.turn) == ("live", "service", "live_run", "session-1", 2)
    assert rec.state_reads == [{"method": "get_reservation", "key": [ECONOMY_RES], "found": True}]
    assert rec.would_block is False and rec.message_sent is None


def test_block_uses_configured_feedback_level():
    out = service(feedback_level="with_reason").check(cancel(BASIC_ECONOMY_RES), CTX)
    assert out.verdict is Verdict.BLOCK
    assert out.message.startswith(BLOCKED_TEXT) and "Reason:" in out.message and "How to fix" not in out.message
    assert out.record.enforced and out.record.feedback_level == "with_reason"


def test_record_mode_never_blocks_or_asks_approval():
    svc = service(mode="record", approval_tools={"cancel_reservation"})
    out = svc.check(cancel(BASIC_ECONOMY_RES), CTX)
    assert out.verdict is Verdict.ALLOW and out.record.would_block and not out.record.enforced
    assert out.approval_reasons == ()


def test_read_call_is_not_checked_or_recorded():
    out = service().check(ToolCall("get_reservation_details", {"reservation_id": ECONOMY_RES}), CTX)
    assert out.verdict is Verdict.ALLOW and not out.checked and out.record is None


def test_replay_source_is_recorded():
    out = service(source="replay").check(cancel(ECONOMY_RES), CTX)
    assert out.record.source == "replay" and out.record.condition == "service"


# ---------------------------------------------------------------- 상태 읽기 실패(판정 불가)와 게이트 예외: 기본값이 다르다


def test_state_read_failure_is_undecidable_and_allowed_by_default():
    out = service(FailingCaller()).check(cancel(ECONOMY_RES), CTX)
    assert out.verdict is Verdict.ALLOW
    [res] = out.decision.undecidable_results
    assert res.undecidable_source.value == "state_unavailable"
    assert out.record.gate_results[0]["undecidable_source"] == "state_unavailable"


def test_undecidable_can_go_to_human_approval():
    out = service(FailingCaller(), on_undecidable="needs_approval").check(cancel(ECONOMY_RES), CTX)
    assert out.verdict is Verdict.NEEDS_APPROVAL and out.approval_reasons == ("undecidable",)
    # 게이트 스스로의 판정 불가(예약 없음)도 같은 설정을 따른다
    out2 = service(on_undecidable="needs_approval").check(cancel("NOPE00"), CTX)
    assert out2.verdict is Verdict.NEEDS_APPROVAL


def test_gate_exception_blocks_by_default_without_leaking_detail():
    out = service().check(ToolCall("update_reservation_baggages", {"reservation_id": ECONOMY_RES}), CTX)
    assert out.verdict is Verdict.BLOCK and out.message == GUARD_ERROR_TEXT
    assert "boom" in out.guard_error and "boom" not in out.message
    assert out.record is None and out.decision is None


def test_gate_exception_can_fail_open():
    out = service(on_gate_error="fail_open").check(ToolCall("update_reservation_baggages", {"reservation_id": ECONOMY_RES}), CTX)
    assert out.verdict is Verdict.ALLOW and out.message is None and out.guard_error


def test_defaults():
    cfg = ServiceConfig()
    assert (cfg.mode, cfg.feedback_level, cfg.on_gate_error, cfg.on_undecidable, cfg.source.value) == (
        Mode.ENFORCE, FeedbackLevel.WITH_HINT, OnGateError.FAIL_CLOSED, OnUndecidable.ALLOW, "live"
    )


# ---------------------------------------------------------------- 승인 도구


def test_approval_tools_send_allowed_calls_to_queue_but_not_blocked_ones():
    svc = service(approval_tools={"cancel_reservation"})
    assert svc.check(cancel(ECONOMY_RES), CTX).verdict is Verdict.NEEDS_APPROVAL
    assert svc.check(cancel(BASIC_ECONOMY_RES), CTX).verdict is Verdict.BLOCK  # 막힌 호출은 승인으로 가지 않는다


def test_approval_tools_must_be_write_tools():
    with pytest.raises(ServiceConfigError):
        service(approval_tools={"get_user_details"})


# ---------------------------------------------------------------- 설정 검사와 측정 분리


def test_service_refuses_measurement_registry_and_source():
    reg = GateRegistry({"cancel_reservation"}, on_state_unavailable=StateFailurePolicy.RAISE)
    with pytest.raises(ServiceConfigError, match="UNDECIDABLE"):
        GuardService(reg, lambda: None, ServiceConfig(), read_tools=frozenset())
    with pytest.raises(ServiceConfigError, match="measurement"):
        ServiceConfig(source="measurement")


def test_run_context_keeps_measurement_and_service_conditions_apart():
    RunContext("r", "A", "0", "s")  # 측정
    RunContext("r", "service", "", "s", "live")
    with pytest.raises(DecisionRecordError):
        RunContext("r", "service", "0", "s")  # 측정 출처에 서비스 조건
    with pytest.raises(DecisionRecordError):
        RunContext("r", "A", "", "s", "live")  # 서비스 출처에 측정 조건


def test_old_measurement_lines_without_source_still_load():
    from tool_call_guard.log import DecisionRecord

    out = service().check(cancel(ECONOMY_RES), CTX)
    data = out.record.to_dict()
    del data["source"]  # source 필드가 생기기 전의 측정 기록 줄
    data["condition"] = "A"
    assert DecisionRecord.from_json_line(json.dumps(data)).source == "measurement"


def test_measurement_loop_does_not_use_service_module():
    import subprocess
    import sys

    code = "import sys; sys.path[:0]=['src']; import agents.graph, agents.tau2_agent; print('tool_call_guard.service' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


# ---------------------------------------------------------------- 가짜 상태 소스


def test_snapshot_caller_is_read_only_and_maps_missing_to_not_found():
    db = {"users": {}, "reservations": {"R1": {"x": [1]}}, "flights": {"F1": {"dates": {"2024-05-01": {"status": "landed"}}}}}
    caller = SnapshotToolCaller(db)
    got = caller("get_reservation_details", {"reservation_id": "R1"})
    got["x"].append(2)
    assert db["reservations"]["R1"]["x"] == [1]
    assert caller("get_flight_status", {"flight_number": "F1", "date": "2024-05-01"}) == "landed"
    for name, args in (("get_user_details", {"user_id": "u"}), ("get_flight_status", {"flight_number": "F1", "date": "2024-05-02"})):
        with pytest.raises(NotFound):
            caller(name, args)


# ---------------------------------------------------------------- 모르는 도구 (읽기·쓰기 목록 밖)


def test_unknown_tool_is_blocked_by_default_without_gate_record():
    out = service().check(ToolCall("delete_user_account", {"user_id": "u"}), CTX)
    assert out.verdict is Verdict.BLOCK and out.unknown_tool and out.message == UNKNOWN_TOOL_TEXT
    assert not out.checked and out.record is None and out.decision is None


def test_unknown_tool_can_be_forwarded_and_record_mode_never_blocks():
    out = service(on_unknown_tool="forward").check(ToolCall("delete_user_account", {}), CTX)
    assert out.verdict is Verdict.ALLOW and out.unknown_tool
    out = service(mode="record").check(ToolCall("delete_user_account", {}), CTX)
    assert out.verdict is Verdict.ALLOW and out.unknown_tool


def test_known_non_write_tools_pass_without_unknown_flag():
    for name in ("calculate", "transfer_to_human_agents", "search_direct_flight"):
        out = service().check(ToolCall(name, {}), CTX)
        assert out.verdict is Verdict.ALLOW and not out.unknown_tool and not out.checked


def test_read_and_write_lists_must_not_overlap():
    reg = GateRegistry({"cancel_reservation"}, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    with pytest.raises(ServiceConfigError, match="같이"):
        GuardService(reg, lambda: None, ServiceConfig(), read_tools=frozenset({"cancel_reservation"}))
    with pytest.raises(ValueError):
        ServiceConfig(on_unknown_tool="maybe")
