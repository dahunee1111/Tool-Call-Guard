"""저장소(server.store) 테스트: 여는 규칙, 한 트랜잭션 저장, 처리 결과, 만료, 두 프로세스 (docs/design-site.md 결정 11 보충)."""

import hashlib
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from eval.splits import REPO_ROOT
from server.store import (
    APPLICATION_ID,
    RECORD_FIELDS,
    SCHEMA_VERSION,
    ApprovalStateError,
    NotFoundError,
    OutcomeStateError,
    Store,
    StoreFileError,
    _inspect,
    format_time,
)
from tests.service_helpers import Clock, assert_consistent, checked

FINAL = ("executed", "upstream_error", "not_executed", "rejected", "expired", "recheck_blocked")
RESULTS = ("executed", "upstream_error", "recheck_blocked")


def save(store, kind, executor="caller", timeout=50.0):
    return store.record_call(*checked(kind), executor=executor, approval_timeout=timeout)


def outcome(store, saved):
    [row] = store._read("SELECT outcome FROM events WHERE seq = ?", (saved.seq,))
    return row["outcome"]


def status(store, saved):
    return store._read("SELECT status FROM approvals WHERE id = ?", (saved.approval_id,))[0]["status"]


def counts(store):
    return {t: store._read(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("decisions", "approvals", "guard_errors", "unknown_tool_calls", "events")}


@pytest.fixture
def clocked():
    store = Store(clock=(clock := Clock()))
    yield store, clock
    assert_consistent(store)
    store.close()


# ---------------------------------------------------------------- 파일을 여는 규칙


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pragma(path, name):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"PRAGMA {name}").fetchone()[0]
    finally:
        conn.close()


@pytest.mark.parametrize("empty_file", [False, True])
def test_new_file(tmp_path, empty_file):
    path = tmp_path / "이름 #1?.sqlite3" if os.name != "nt" else tmp_path / "이름 #1.sqlite3"
    if empty_file:
        path.write_bytes(b"")
    store = Store(path)
    save(store, "block")
    assert [store._conn.execute(f"PRAGMA {n}").fetchone()[0] for n in ("journal_mode", "busy_timeout", "synchronous", "foreign_keys")] == ["wal", 5000, 2, 1]
    store.close()
    assert (pragma(path, "application_id"), pragma(path, "user_version")) == (APPLICATION_ID, SCHEMA_VERSION)
    again = Store(path)
    assert counts(again)["decisions"] == 1
    again.close()


def make_file(path, *statements, journal="DELETE"):
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute(f"PRAGMA journal_mode = {journal}")
    for s in statements:
        conn.execute(s)
    conn.close()


COLUMNS = ", ".join(f'"{n}"' for n in RECORD_FIELDS)
SKELETON = (f"CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, verdict TEXT NOT NULL, {COLUMNS})",
            "CREATE TABLE approvals (id TEXT PRIMARY KEY)", "CREATE TABLE guard_errors (id INTEGER)")
OURS = f"PRAGMA application_id = {APPLICATION_ID}"


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize(("statements", "reason"), [
    (SKELETON, "새 파일을 쓴다"),
    ((*SKELETON, OURS), "버전이 0"),
    ((*SKELETON, OURS, f"PRAGMA user_version = {SCHEMA_VERSION + 1}"), "새 파일을 쓴다"),
    (("CREATE TABLE notes (x)",), "다른 프로그램"),
    (("CREATE TABLE notes (x)", "PRAGMA user_version = 1"), "다른 프로그램"),
    ((*SKELETON, "PRAGMA application_id = 7", "PRAGMA user_version = 1"), "다른 프로그램"),
    (("PRAGMA user_version = 1",), "다른 프로그램"),
    ((OURS,), "버전이 0"),
    ((OURS, "PRAGMA user_version = 1"), "decisions 표의 열"),
    (("CREATE TABLE decisions (id, verdict, other)", OURS, "PRAGMA user_version = 1"), "decisions 표의 열"),
])
def test_other_files_are_refused_untouched(tmp_path, statements, reason, journal):
    path = tmp_path / "f.sqlite3"
    make_file(path, *statements, journal=journal)
    before = sha256(path)
    with pytest.raises(StoreFileError, match=reason) as e:
        Store(path)
    assert str(path) in str(e.value) and sha256(path) == before


def test_files_that_are_not_sqlite_are_refused_untouched(tmp_path):
    path = tmp_path / "f.sqlite3"
    path.write_text("not a database" * 100, encoding="utf-8")
    before = sha256(path)
    with pytest.raises(StoreFileError):
        Store(path)
    assert sha256(path) == before
    with pytest.raises(StoreFileError):
        Store(tmp_path / "missing" / "f.sqlite3")


def test_unfinished_wal_of_a_refused_file_is_not_merged(tmp_path):
    """다른 프로그램이 WAL을 남기고 죽은 파일. 그냥 열었다 닫으면 SQLite가 WAL을 합쳐 파일을 바꾼다."""
    live = tmp_path / "live.db"
    conn = sqlite3.connect(live, isolation_level=None)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE notes (x)")
    path, wal = tmp_path / "f.sqlite3", tmp_path / "f.sqlite3-wal"
    path.write_bytes(live.read_bytes())
    wal.write_bytes((tmp_path / "live.db-wal").read_bytes())
    conn.close()
    before = sha256(path), sha256(wal)
    with pytest.raises(StoreFileError, match="다른 프로그램"):
        Store(path)
    assert (sha256(path), sha256(wal)) == before


def test_only_one_place_starts_a_transaction():
    """쓰기는 모두 _write()를 거친다. 다른 곳에서 BEGIN을 쓰거나 파이썬의 암묵적 트랜잭션에 기대면 실패한다."""
    source = (REPO_ROOT / "src" / "server" / "store.py").read_text(encoding="utf-8")
    assert re.findall(r'execute\("(BEGIN[^"]*)"', source) == ["BEGIN IMMEDIATE"] and "with self._conn" not in source
    for folder in ("server", "proxy"):
        for path in (REPO_ROOT / "src" / folder).glob("*.py"):
            assert path.name == "store.py" or "import sqlite3" not in path.read_text(encoding="utf-8"), path


def test_every_change_happens_inside_an_immediate_transaction(tmp_path):
    """실제로 돌린 SQL을 본다: 바꾸는 문장은 모두 BEGIN IMMEDIATE와 COMMIT 사이에 있다."""
    store = Store(tmp_path / "g.sqlite3", clock=(clock := Clock()))
    seen = []
    store._conn.set_trace_callback(seen.append)
    first, second, third = (save(store, "approval", "proxy") for _ in range(3))
    store.decide_approval(first.approval_id, approve=True, by="a")
    store.record_recheck(first.approval_id, checked("allow")[2].record, "allow")
    store.record_result(first.seq, "executed")
    store.expire_approval(second.approval_id)
    clock.advance(60)
    assert store.get_approval(third.approval_id)["status"] == "expired"
    store._conn.set_trace_callback(None)
    inside = False
    for sql in seen:
        if sql.startswith("BEGIN"):
            assert sql == "BEGIN IMMEDIATE" and not inside
            inside = True
        elif sql in ("COMMIT", "ROLLBACK"):
            inside = False
        elif sql.startswith(("INSERT", "UPDATE", "DELETE")):
            assert inside, sql
    assert not inside and seen.count("BEGIN IMMEDIATE") == 8
    store.close()


# ---------------------------------------------------------------- 시각


def test_time_text_sorts_like_time():
    base = datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    rng = random.Random(1)
    moments = [base + timedelta(milliseconds=rng.randrange(-10**10, 10**10)) for _ in range(500)] + [base, base + timedelta(seconds=1)]
    moments += [m.astimezone(timezone(timedelta(hours=9))) for m in moments[:50]]
    texts = [format_time(m) for m in moments]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00", t) for t in texts)
    assert sorted(texts) == [format_time(m) for m in sorted(moments)]
    with pytest.raises(ValueError):
        format_time(datetime(2026, 1, 1))


# ---------------------------------------------------------------- 한 트랜잭션 저장


@pytest.mark.parametrize("kind", ["allow", "block", "record", "approval", "error", "error open", "unknown", "unknown forward"])
def test_each_call_leaves_one_record_and_one_event(clocked, kind):
    store, _ = clocked
    saved = save(store, kind)
    table = {"decision": "decisions", "guard_error": "guard_errors", "unknown_tool": "unknown_tool_calls"}[saved.kind]
    expected = {**dict.fromkeys(counts(store), 0), table: 1, "events": 1, "approvals": int(kind == "approval")}
    assert counts(store) == expected
    [item] = store.list_activity(10)
    # 얼려 둔 인자가 안쪽까지 보통 JSON으로 남는다
    assert item["arguments"]["bags"] == [{"count": 1}] and item["recorded_at"] == "2026-12-29T09:00:00.000+00:00"


def test_read_calls_leave_nothing(clocked):
    store, _ = clocked
    assert save(store, "read") is None and set(counts(store).values()) == {0}


@pytest.mark.parametrize("broken", ["decisions", "approvals", "guard_errors", "unknown_tool_calls", "events"])
def test_a_failure_in_the_middle_leaves_nothing(clocked, broken):
    store, _ = clocked
    store._conn.execute(f"CREATE TRIGGER fail BEFORE INSERT ON {broken} BEGIN SELECT RAISE(ABORT, 'injected'); END")
    failed = 0
    for kind in ("approval", "error", "unknown"):
        before = counts(store)
        try:
            save(store, kind)
        except sqlite3.IntegrityError as e:
            assert "injected" in str(e)
            failed += 1
            assert counts(store) == before, kind
        assert_consistent(store)
    assert failed == (3 if broken == "events" else 1)
    store._conn.execute("DROP TRIGGER fail")
    save(store, "approval")  # 실패한 트랜잭션이 남아 있지 않다


def test_state_and_outcome_change_together(clocked):
    """승인 항목은 바꿨는데 events를 바꾸지 못하면 둘 다 그대로다."""
    store, clock = clocked
    saved = save(store, "approval")
    store._conn.execute("CREATE TRIGGER fail BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'injected'); END")
    clock.advance(10)
    for change in (lambda: store.decide_approval(saved.approval_id, approve=False, by="a"), lambda: store.expire_approval(saved.approval_id)):
        with pytest.raises(sqlite3.IntegrityError):
            change()
        assert (status(store, saved), outcome(store, saved)) == ("pending", "waiting")
    clock.advance(50)
    with pytest.raises(sqlite3.IntegrityError):
        store.list_approvals()
    assert (status(store, saved), outcome(store, saved)) == ("pending", "waiting")
    store._conn.execute("DROP TRIGGER fail")


def test_values_outside_the_lists_are_refused(clocked):
    store, _ = clocked
    saved = save(store, "block")
    for sql in ("UPDATE events SET outcome = 'done'", "UPDATE events SET executor = 'me'", "UPDATE events SET kind = 'read'",
                f"INSERT INTO events (kind, ref_id, executor, recorded_at) VALUES ('decision', {saved.ref_id}, 'caller', '')"):
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute(sql)


# ---------------------------------------------------------------- 처리 결과: 표의 줄마다


@pytest.mark.parametrize(("kind", "executor", "timeout", "first"), [
    # 프록시가 upstream에 보내는 호출: 답이 오기 전에는 모른다
    *[(k, "proxy", None, None) for k in ("allow", "record", "unknown forward", "error open")],
    # 프록시가 보내지 않는 호출
    *[(k, "proxy", None, "not_executed") for k in ("block", "unknown", "error")],
    ("approval", "proxy", None, "not_executed"),  # 승인을 기다리지 않는 프록시
    ("approval", "proxy", 50, "waiting"),
    *[(k, "caller", 50, None) for k in ("allow", "record", "block", "unknown", "unknown forward", "error", "error open")],
    ("approval", "caller", 50, "waiting"),
])
def test_first_outcome(clocked, kind, executor, timeout, first):
    store, _ = clocked
    saved = save(store, kind, executor, timeout)
    assert outcome(store, saved) == first and store.list_activity(1)[0]["executor"] == executor
    assert (saved.approval_id is not None) is (first == "waiting")
    for result in RESULTS:
        if executor == "proxy" and first is None and result != "recheck_blocked":
            continue
        with pytest.raises(OutcomeStateError):  # 막은 호출, 기다리는 호출, 서버가 모르는 호출에는 적을 수 없다
            store.record_result(saved.seq, result)
    assert outcome(store, saved) == first


@pytest.mark.parametrize("result", ["executed", "upstream_error"])
def test_forwarded_call_gets_its_result_once(clocked, result):
    store, _ = clocked
    saved = save(store, "allow", "proxy", None)
    store.record_result(saved.seq, result)
    for other in RESULTS:
        with pytest.raises(OutcomeStateError):
            store.record_result(saved.seq, other)
    assert outcome(store, saved) == result


@pytest.mark.parametrize("executor", ["caller", "proxy"])
def test_decided_approvals(clocked, executor):
    store, _ = clocked
    yes, no, gone = (save(store, "approval", executor) for _ in range(3))
    assert store.decide_approval(yes.approval_id, approve=True, by="kim", note="ok")["status"] == "approved"
    store.decide_approval(no.approval_id, approve=False, by="kim")
    store.expire_approval(gone.approval_id)
    assert [outcome(store, s) for s in (yes, no, gone)] == ["waiting" if executor == "proxy" else None, "rejected", "expired"]
    for saved in (yes, no, gone):
        for again in (lambda s: store.decide_approval(s.approval_id, approve=True, by="x"), lambda s: store.expire_approval(s.approval_id)):
            with pytest.raises(ApprovalStateError):
                again(saved)
    for saved in (no, gone) if executor == "proxy" else (yes, no, gone):
        with pytest.raises(OutcomeStateError):
            store.record_result(saved.seq, "executed")


@pytest.mark.parametrize("result", RESULTS)
@pytest.mark.parametrize("late", [False, True])
def test_approved_proxy_call(clocked, result, late):
    """승인된 호출은 프록시가 결과를 한 번 적는다. 만료 시각이 지나도록 적지 않으면 모른다고 비우고, 늦게 와도 받는다."""
    store, clock = clocked
    saved = save(store, "approval", "proxy")
    with pytest.raises(OutcomeStateError):
        store.record_result(saved.seq, result)  # 승인 전
    store.decide_approval(saved.approval_id, approve=True, by="kim")
    clock.advance(49.999)
    store.list_activity(1)
    assert outcome(store, saved) == "waiting"
    if late:
        clock.advance(0.001)
        assert store.list_activity(1)[0]["outcome"] is None and status(store, saved) == "approved"
    store.record_result(saved.seq, result)
    assert outcome(store, saved) == result
    clock.advance(1000)
    assert store.list_activity(1)[0]["outcome"] == result
    with pytest.raises(OutcomeStateError):
        store.record_result(saved.seq, "executed")


def test_final_outcomes_are_never_rewritten(clocked):
    """끝난 결과 여섯이 모두 그대로다. 결과를 바꾸는 함수를 전부 불러 본다."""
    store, clock = clocked
    ends = {}
    for name in FINAL:
        saved = save(store, "block", "proxy", None) if name == "not_executed" else save(store, "approval", "proxy")
        if name in RESULTS:
            store.decide_approval(saved.approval_id, approve=True, by="k")
            store.record_result(saved.seq, name)
        elif name == "rejected":
            store.decide_approval(saved.approval_id, approve=False, by="k")
        elif name == "expired":
            store.expire_approval(saved.approval_id)
        ends[name] = saved
    clock.advance(1000)
    store.list_approvals()
    for name, saved in ends.items():
        for result in RESULTS:
            with pytest.raises(OutcomeStateError):
                store.record_result(saved.seq, result)
        if saved.approval_id:
            for change in (lambda: store.decide_approval(saved.approval_id, approve=False, by="k"), lambda: store.expire_approval(saved.approval_id)):
                with pytest.raises(ApprovalStateError):
                    change()
        assert outcome(store, saved) == name


def test_recheck_record_has_no_event_and_is_linked_once(clocked):
    store, _ = clocked
    saved, record = save(store, "approval", "proxy"), checked("allow")[2].record
    before = counts(store)
    with pytest.raises(ApprovalStateError):
        store.record_recheck(saved.approval_id, record, "allow")  # 승인 전
    assert counts(store) == before
    store.decide_approval(saved.approval_id, approve=True, by="k")
    recheck = store.record_recheck(saved.approval_id, record, "allow")
    assert store.get_approval(saved.approval_id)["recheck_decision_id"] == recheck != saved.ref_id
    assert counts(store) == {**before, "decisions": before["decisions"] + 1} and len(store.list_activity(10)) == 1
    with pytest.raises(ApprovalStateError):
        store.record_recheck(saved.approval_id, record, "allow")
    assert counts(store)["decisions"] == before["decisions"] + 1


def test_unknown_ids_and_wrong_arguments(clocked):
    store, _ = clocked
    for call in (lambda: store.record_result(9, "executed"), lambda: store.expire_approval("x"), lambda: store.get_approval("x"),
                 lambda: store.decide_approval("x", approve=True, by="k"), lambda: store.record_recheck("x", checked("allow")[2].record, "allow")):
        with pytest.raises(NotFoundError):
            call()
    with pytest.raises(ValueError):
        save(store, "approval", "caller", None)
    with pytest.raises(ValueError):
        store.record_result(1, "rejected")
    assert set(counts(store).values()) == {0}


# ---------------------------------------------------------------- 만료


@pytest.mark.parametrize("approve", [True, False])
def test_expiry_boundary(clocked, approve):
    store, clock = clocked
    in_time, exact, late = (save(store, "approval", timeout=t) for t in (10, 9.999, 5))
    clock.advance(9.999)
    assert store.decide_approval(in_time.approval_id, approve=approve, by="k")["status"] == ("approved" if approve else "rejected")
    for saved in (exact, late):  # 만료 시각과 같아도 늦은 것이다
        with pytest.raises(ApprovalStateError, match="expired"):
            store.decide_approval(saved.approval_id, approve=approve, by="k")
        assert (status(store, saved), outcome(store, saved)) == ("expired", "expired")


def test_time_is_read_after_the_lock(tmp_path):
    """다른 연결이 쓰는 동안 기다리다가 만료 시각을 넘긴 승인은 받지 않는다."""
    path = tmp_path / "g.sqlite3"
    store = Store(path, clock=(clock := Clock()))
    saved = save(store, "approval")
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    result = []

    def approve():
        try:
            result.append(store.decide_approval(saved.approval_id, approve=True, by="k")["status"])
        except ApprovalStateError as e:
            result.append(str(e))

    thread = threading.Thread(target=approve)
    thread.start()
    time.sleep(0.3)
    clock.advance(60)
    other.execute("COMMIT")
    thread.join(10)
    other.close()
    assert len(result) == 1 and "expired" in result[0]
    assert_consistent(store)
    store.close()


def test_write_takes_the_lock_before_it_reads(tmp_path):
    path = tmp_path / "g.sqlite3"
    store, other = Store(path), sqlite3.connect(path, isolation_level=None, timeout=0)
    with store._write():
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.execute("BEGIN IMMEDIATE")
    other.execute("BEGIN IMMEDIATE")
    other.execute("ROLLBACK")
    other.close()
    store.close()


def assert_one_winner(store, saved, approved, expired):
    assert not set(approved) & set(expired) and {*approved, *expired} == {s.approval_id for s in saved}
    for s in saved:
        want = ("approved", None) if s.approval_id in approved else ("expired", "expired")
        assert (status(store, s), outcome(store, s)) == want
    assert_consistent(store)


def test_approve_and_expire_race_between_threads(tmp_path):
    path = tmp_path / "g.sqlite3"
    stores = Store(path), Store(path)
    saved = [save(stores[0], "approval") for _ in range(100)]
    barrier, won, errors = threading.Barrier(2), ([], []), []

    def run(side):
        store = stores[side]
        for s in saved:
            barrier.wait(10)
            try:
                store.expire_approval(s.approval_id) if side else store.decide_approval(s.approval_id, approve=True, by="k")
                won[side].append(s.approval_id)
            except ApprovalStateError:
                pass
            except Exception as e:
                errors.append(e)

    threads = [threading.Thread(target=run, args=(side,)) for side in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    assert_one_winner(stores[0], saved, *won)
    for store in stores:
        store.close()


# ---------------------------------------------------------------- 두 프로세스


class Worker:
    def __init__(self, *args):
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO_ROOT / "src"), str(REPO_ROOT)]), "PYTHONUTF8": "1"}
        self.process = subprocess.Popen([sys.executable, "-m", "tests.store_worker", *map(str, args)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env, cwd=REPO_ROOT)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate()

    def line(self):
        text = self.process.stdout.readline()
        if not text:
            raise AssertionError(self.process.stderr.read())
        return text.strip()

    def send(self, text):
        self.process.stdin.write(f"{text}\n")
        self.process.stdin.flush()


def run_together(*jobs):
    """프로세스들을 같은 순간에 시작하고 결과를 모은다."""
    workers = [Worker(*job) for job in jobs]
    try:
        for w in workers:
            assert w.line() == "ready"
        start = time.time() + 0.3
        for w in workers:
            w.send(start)
        return [json.loads(w.line()) for w in workers]
    finally:
        for w in workers:
            w.__exit__()


def report_slowest(results, record_property, capfd):
    """가장 오래 걸린 쓰기를 남긴다. 디스크 속도에 달린 값이라 검사하지 않는다. CI의 출력에서도 보이게 한다."""
    slowest = max(r["slowest"] for r in results)
    record_property("slowest_write", slowest)
    with capfd.disabled():
        print(f"\n[두 프로세스, 가장 오래 걸린 쓰기 {slowest:.3f}초]", end="")


def test_two_processes_write_the_same_file(tmp_path, record_property, capfd):
    path, n = tmp_path / "g.sqlite3", 300
    Store(path).close()
    results = run_together(("write", path, "one", n), ("write", path, "two", n))  # locked 오류가 나면 결과 대신 오류가 온다
    store = Store(path)
    assert_consistent(store)
    seqs = [r["seqs"] for r in results]
    assert sorted(seqs[0] + seqs[1]) == list(range(1, 2 * n + 1))
    # 둘이 실제로 겹쳤다 (한쪽이 다 쓴 뒤에 다른 쪽이 시작한 것이 아니다)
    assert min(seqs[0]) < max(seqs[1]) and min(seqs[1]) < max(seqs[0])
    assert counts(store) == {"decisions": n, "approvals": n // 2, "guard_errors": n // 2, "unknown_tool_calls": n // 2, "events": 2 * n}
    listed = [i["seq"] for i in store.list_activity(200)]
    assert listed == list(range(2 * n - 199, 2 * n + 1))
    report_slowest(results, record_property, capfd)
    # 다른 프로세스가 승인한 것이 보인다
    assert {i["decided_by"] for i in store.list_approvals("approved")} == {"one", "two"}
    store.close()


def test_approve_and_expire_race_between_processes(tmp_path, record_property, capfd):
    path = tmp_path / "g.sqlite3"
    store = Store(path)
    saved = [save(store, "approval", timeout=3600) for _ in range(100)]
    ids = [s.approval_id for s in saved]
    results = run_together(("decide", path, "approve", *ids), ("decide", path, "expire", *ids))
    assert_one_winner(store, saved, *(r["won"] for r in results))
    report_slowest(results, record_property, capfd)
    store.close()


def test_two_processes_create_the_same_file(tmp_path):
    paths = [tmp_path / f"g{i}.sqlite3" for i in range(20)]
    assert run_together(("create", *paths), ("create", *paths)) == [{"opened": 20}] * 2
    for path in paths:
        store = Store(path)
        assert counts(store)["events"] == 2
        assert_consistent(store)
        store.close()


def test_a_file_created_while_it_is_being_inspected_is_not_refused(tmp_path):
    """버전과 표 목록을 읽는 사이에 다른 프로세스가 표를 만들어도, 섞인 값을 보고 남의 파일이라고 하지 않는다."""
    path = tmp_path / "g.sqlite3"
    path.write_bytes(b"")
    conn = sqlite3.connect(path)

    class Interrupted:
        created = False

        def execute(self, sql):
            rows = conn.execute(sql).fetchall()
            if not self.created:
                self.created = True
                Store(path).close()
            return Rows(rows)

    class Rows(list):
        def fetchone(self):
            return self[0]

    assert _inspect(Interrupted(), str(path)) is True  # 처음 읽은 순간의 모습. 만들 때 잠금 안에서 다시 본다
    assert _inspect(conn, str(path)) is False
    conn.close()


def test_reading_does_not_wait_for_a_writer_in_another_process(tmp_path):
    path = tmp_path / "g.sqlite3"
    store = Store(path)
    saved = save(store, "approval", timeout=3600)
    with Worker("hold", path) as worker:
        assert worker.line() == "ready"
        worker.send(0)
        assert worker.line() == "holding"
        began = time.perf_counter()
        assert store.get_approval(saved.approval_id)["status"] == "pending" and len(store.list_approvals()) == 1
        assert [i["seq"] for i in store.list_activity(10)] == [saved.seq]  # 아직 커밋하지 않은 삭제는 보이지 않는다
        assert time.perf_counter() - began < 1
        worker.send("")
        assert worker.line() == "{}"
    assert_consistent(store)
    store.close()
