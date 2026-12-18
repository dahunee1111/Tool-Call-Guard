from datetime import datetime, timezone

import pytest

from tests.fakes import CabinGate, FakeAirlineState, reservation
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS, RecordingStateReader
from tool_call_guard.core import GateRegistry, Mode, ToolCall
from tool_call_guard.feedback import FeedbackLevel, render_block
from tool_call_guard.log import (
    DecisionLog,
    DecisionRecord,
    DecisionRecordError,
    RunContext,
    count_blocks,
    make_record,
)

FIXED_TIME = datetime(2026, 12, 18, 0, 0, 0, tzinfo=timezone.utc)


def setup(cabin="basic_economy"):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS)
    reg.register(CabinGate())
    reader = RecordingStateReader(FakeAirlineState(reservations={"RES001": reservation(cabin=cabin)}))
    return reg, reader


def call(reservation_id="RES001", call_id="c1"):
    return ToolCall("update_reservation_flights", {"reservation_id": reservation_id, "flights": []}, call_id)


def record(decision, reader, reg, *, mode, task_id="0", trial=0, level=None, message=None):
    return make_record(
        decision,
        RunContext("run", "E" if mode is Mode.ENFORCE else "A", task_id, trial),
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
        record(same, reader, reg, mode=Mode.RECORD, task_id="0", trial=0),
        record(same_again, reader, reg, mode=Mode.RECORD, task_id="0", trial=0),
        record(same_again, reader, reg, mode=Mode.RECORD, task_id="0", trial=0),
        record(same, reader, reg, mode=Mode.RECORD, task_id="0", trial=1),
    ]
    reg2, reader2 = setup(cabin="economy")
    records.append(record(reg2.evaluate(call(), reader2), reader2, reg2, mode=Mode.RECORD, task_id="5", trial=0))

    counts = count_blocks(records)
    assert counts[("0", 0)] == {"blocked": 3, "repeated": 2}
    assert counts[("0", 1)] == {"blocked": 1, "repeated": 0}
    assert ("5", 0) not in counts  # 차단이 없던 시행
