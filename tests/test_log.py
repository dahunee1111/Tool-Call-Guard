from datetime import datetime, timezone

import pytest

from tests.fakes import CabinGate, FakeAirlineState, reservation
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, RecordingStateReader
from tool_call_guard.core import GateRegistry, GateResult, Mode, StateFailurePolicy, StateUnavailable, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block
from tool_call_guard.log import (
    DecisionLog,
    DecisionRecord,
    DecisionRecordError,
    RunContext,
    count_blocks,
    count_undecidable,
    make_record,
)

FIXED_TIME = datetime(2026, 12, 18, 0, 0, 0, tzinfo=timezone.utc)


def setup(cabin="basic_economy"):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    reg.register(CabinGate())
    reader = RecordingStateReader(FakeAirlineState(reservations={"RES001": reservation(cabin=cabin)}))
    return reg, reader


def call(reservation_id="RES001", call_id="c1"):
    return ToolCall(
        "update_reservation_flights",
        {"reservation_id": reservation_id, "flights": [{"flight_number": "HAT001", "date": "2024-05-20"}]},
        call_id,
    )


def record(decision, reader, reg, *, mode, task_id="0", sim="s0", level=None, message=None, run_name="run", condition=None):
    condition = condition or ("E" if mode is Mode.ENFORCE else "A")
    return make_record(
        decision,
        RunContext(run_name, condition, task_id, sim),
        mode=mode,
        gate_set_fingerprint=reg.fingerprint(),
        state_reads=reader.reads,
        feedback_level=level,
        message_sent=message,
        turn=3,
        our_commit="abc",
        recorded_at=FIXED_TIME,
    )


def test_enforced_record_has_everything_and_round_trips(tmp_path):
    reg, reader = setup()
    decision = reg.evaluate(call(), reader)
    message = render_block(decision, FeedbackLevel.WITH_HINT)
    rec = record(decision, reader, reg, mode=Mode.ENFORCE, level=FeedbackLevel.WITH_HINT, message=message)

    assert rec.would_block and rec.enforced
    assert rec.blocking_gates == ["test_cabin"]
    assert rec.message_sent == message
    assert rec.gate_results[0]["facts"] == {"cabin": "basic_economy"}
    assert rec.state_reads == [{"method": "get_reservation", "key": ["RES001"], "found": True}]
    assert rec.call_fingerprint == call().fingerprint()
    # 중첩 인자는 읽기 전용 자료형이 아니라 보통 JSON 목록·사전으로 기록된다
    assert rec.arguments["flights"] == [{"flight_number": "HAT001", "date": "2024-05-20"}]
    assert rec.gate_set_fingerprint == reg.fingerprint()

    log = DecisionLog(tmp_path / "decisions.jsonl")
    log.append(rec)
    assert log.read() == [rec]
    assert DecisionRecord.from_json_line(rec.to_json_line()) == rec


def test_record_mode_computes_would_block_but_sends_nothing():
    reg, reader = setup()
    rec = record(reg.evaluate(call(), reader), reader, reg, mode=Mode.RECORD)
    assert rec.would_block is True
    assert rec.enforced is False
    assert rec.message_sent is None and rec.feedback_level is None


def test_enforced_block_without_message_is_rejected():
    reg, reader = setup()
    with pytest.raises(DecisionRecordError):
        record(reg.evaluate(call(), reader), reader, reg, mode=Mode.ENFORCE)


def test_message_without_block_is_rejected():
    reg, reader = setup(cabin="economy")
    with pytest.raises(DecisionRecordError):
        record(reg.evaluate(call(), reader), reader, reg, mode=Mode.ENFORCE, level=FeedbackLevel.BLOCK_ONLY, message="x")


def test_unchecked_read_call_is_not_recorded():
    reg, reader = setup()
    decision = reg.evaluate(ToolCall("get_user_details", {"user_id": "u"}), reader)
    with pytest.raises(DecisionRecordError):
        record(decision, reader, reg, mode=Mode.RECORD)


def test_count_blocks_per_trial_and_repeats():
    reg, reader = setup()
    same = reg.evaluate(call(call_id="c1"), reader)
    same_again = reg.evaluate(call(call_id="c2"), reader)  # 같은 인자, 다른 call_id → 같은 지문
    records = [
        record(same, reader, reg, mode=Mode.RECORD, task_id="0", sim="s0"),
        record(same_again, reader, reg, mode=Mode.RECORD, task_id="0", sim="s0"),
        record(same_again, reader, reg, mode=Mode.RECORD, task_id="0", sim="s0"),
        record(same, reader, reg, mode=Mode.RECORD, task_id="0", sim="s1"),
    ]
    reg2, reader2 = setup(cabin="economy")
    records.append(record(reg2.evaluate(call(), reader2), reader2, reg2, mode=Mode.RECORD, task_id="5", sim="s0"))

    counts = count_blocks(records)
    assert counts[("run", "A", "0", "s0")] == {"blocked": 3, "repeated": 2}
    assert counts[("run", "A", "0", "s1")] == {"blocked": 1, "repeated": 0}
    assert ("run", "A", "5", "s0") not in counts  # 차단이 없던 시행


def test_count_blocks_keeps_runs_and_conditions_apart():
    reg, reader = setup()
    decision = reg.evaluate(call(), reader)  # 모든 기록이 같은 과제·시행·호출 지문
    message = render_block(decision, FeedbackLevel.BLOCK_ONLY)
    records = [
        record(decision, reader, reg, mode=Mode.RECORD, condition="A"),
        record(decision, reader, reg, mode=Mode.RECORD, condition="A"),
        record(decision, reader, reg, mode=Mode.ENFORCE, condition="C", level=FeedbackLevel.BLOCK_ONLY, message=message),
        record(decision, reader, reg, mode=Mode.RECORD, condition="A", run_name="run_2"),
    ]
    counts = count_blocks(records)
    assert counts == {
        ("run", "A", "0", "s0"): {"blocked": 2, "repeated": 1},
        ("run", "C", "0", "s0"): {"blocked": 1, "repeated": 0},
        ("run_2", "A", "0", "s0"): {"blocked": 1, "repeated": 0},
    }


class AmbiguousGate:
    """테스트 전용: 항상 스스로 판정 불가를 낸다 (정책이 모호한 경우)."""

    gate_id = "test_ambiguous"
    version = 1
    tool_names = frozenset({"update_reservation_flights"})
    rule_refs = ("policy.md:7",)

    def check(self, call, state):
        return GateResult.undecidable(self.gate_id, self.rule_refs, why="policy line is ambiguous")


def test_count_undecidable_separates_source_and_condition():
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.UNDECIDABLE)
    reg.register(CabinGate())
    reg.register(AmbiguousGate())
    ok = RecordingStateReader(FakeAirlineState(reservations={"RES001": reservation(cabin="economy")}))
    down = RecordingStateReader(FakeAirlineState(unavailable=True))

    both = reg.evaluate(call(), down)  # CabinGate: 읽기 실패, AmbiguousGate: 스스로 판정 불가
    only_gate = reg.evaluate(call(), ok)  # CabinGate: 허용, AmbiguousGate: 스스로 판정 불가
    records = [
        record(both, down, reg, mode=Mode.RECORD, condition="A"),
        record(only_gate, ok, reg, mode=Mode.RECORD, condition="A"),
        record(only_gate, ok, reg, mode=Mode.RECORD, condition="B"),
    ]
    sources = {g["gate_id"]: g["undecidable_source"] for g in records[0].gate_results}
    assert sources == {"test_cabin": "state_unavailable", "test_ambiguous": "gate"}
    assert DecisionRecord.from_json_line(records[0].to_json_line()) == records[0]

    assert count_undecidable(records) == {
        ("run", "A"): {"gate": 2, "state_unavailable": 1},
        ("run", "B"): {"gate": 1, "state_unavailable": 0},
    }


def test_concurrent_appends_from_many_threads_keep_every_line_intact(tmp_path):
    """τ²-bench처럼 여러 스레드(시행)가 각자 DecisionLog 객체로 같은 파일에 쓴다."""
    import threading

    reg, reader = setup()
    decision = reg.evaluate(call(), reader)
    path = tmp_path / "decisions.jsonl"
    threads_n, per_thread = 32, 300  # 잠금 없이 돌리면 이 규모에서 줄이 사라진다 (2026-12-18 확인: 9600줄 중 8638줄만 남음)
    start = threading.Barrier(threads_n)

    def worker(i):
        log = DecisionLog(path)  # 시행마다 따로 만든 객체
        rec = record(decision, reader, reg, mode=Mode.RECORD, task_id=str(i), sim="s0")
        start.wait()
        for _ in range(per_thread):
            log.append(rec)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == threads_n * per_thread
    records = DecisionLog(path).read()  # 모든 줄이 온전한 JSON
    counts = count_blocks(records)
    assert all(counts[("run", "A", str(i), "s0")]["blocked"] == per_thread for i in range(threads_n))


def test_same_file_shares_one_lock(tmp_path):
    a = DecisionLog(tmp_path / "x.jsonl")
    b = DecisionLog(tmp_path / "sub" / ".." / "x.jsonl")
    c = DecisionLog(tmp_path / "y.jsonl")
    assert a._lock is b._lock
    assert a._lock is not c._lock


def test_withheld_only_for_unblocked_call_in_enforce_mode():
    reg, reader = setup(cabin="economy")  # 허용 판정
    allowed = reg.evaluate(call(), reader)
    base = dict(context=RunContext("run", "E", "0", "s0"), gate_set_fingerprint=reg.fingerprint())
    rec = make_record(allowed, mode=Mode.ENFORCE, withheld=True, **base)
    assert rec.withheld is True and rec.enforced is False
    with pytest.raises(DecisionRecordError):  # 기록 모드에서는 보류하지 않는다
        make_record(allowed, mode=Mode.RECORD, withheld=True, **base)
    reg2, reader2 = setup()  # 차단 판정
    blocked = reg2.evaluate(call(), reader2)
    with pytest.raises(DecisionRecordError):  # 막힌 호출 자체는 withheld가 아니다
        make_record(blocked, mode=Mode.ENFORCE, withheld=True, feedback_level=FeedbackLevel.BLOCK_ONLY, message_sent="x", **base)


def test_sim_id_is_required():
    with pytest.raises(DecisionRecordError):
        RunContext("run", "A", "0", "")
