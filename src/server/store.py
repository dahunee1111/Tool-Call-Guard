"""가드 서버와 MCP 프록시의 저장소 (표준 라이브러리 sqlite3).

표 다섯 개:
- decisions: 검사한 쓰기 호출마다 한 줄. 열은 DecisionRecord의 필드와 똑같다 (필드 목록에서 표를 만든다).
  측정의 판정 기록(JSON Lines)과 형식이 하나다. 저장소가 붙이는 것은 id와 verdict뿐이다.
- approvals: 사람 승인 대기열. 판정 하나에 승인 하나. 만료 시각이 있다.
- guard_errors: 게이트 예외 등 판정이 끝까지 돌지 못한 경우. 응답에는 내보내지 않는 자세한 내용도 남긴다.
- unknown_tool_calls: 읽기 목록에도 쓰기 목록에도 없는 도구의 호출 (on_unknown_tool). 게이트를 돌지 않았으므로
  판정 기록이 아니다. 막았든 전달했든 남긴다.
- events: 위 세 기록을 일어난 순서로 잇는 줄. 호출 하나에 하나다. 누가 실행하는지(executor)와 처리 결과(outcome)를 든다.
  승인 뒤의 재판정 기록만 events 줄이 없다 (원래 호출의 outcome에 담는다).

모델 메시지, 대화 내용, API 키는 저장하지 않는다.

여러 스레드와 여러 프로세스가 한 파일을 쓴다. 스레드끼리는 연결 하나를 잠금 안에서만 쓰고, 프로세스끼리는
SQLite의 잠금에 기댄다. 쓰기는 모두 _write()를 거친다. 규칙과 이유는 docs/design-site.md 결정 11 보충에 있다.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

from tool_call_guard.core import ToolCall, thaw
from tool_call_guard.log import DecisionRecord
from tool_call_guard.service import CheckOutcome, CheckRequestContext, ServiceConfig, Verdict

APPLICATION_ID = 0x54434731  # "TCG1". 다른 프로그램의 SQLite 파일과 가른다
SCHEMA_VERSION = 1
BUSY_TIMEOUT_MS = 5000

Executor = Literal["proxy", "caller"]  # 호출을 실행하는 쪽: 프록시, 또는 HTTP로 판정만 받아 간 쪽
Result = Literal["executed", "upstream_error", "recheck_blocked"]  # 프록시가 실행한 뒤에 적는 결과

RECORD_FIELDS = [f.name for f in dataclasses.fields(DecisionRecord)]
_JSON_FIELDS = {f.name for f in dataclasses.fields(DecisionRecord) if str(f.type).startswith(("list", "dict"))}
_BOOL_FIELDS = {f.name for f in dataclasses.fields(DecisionRecord) if str(f.type) == "bool"}
_RECORD_COLUMNS = ", ".join(f'"{n}"' for n in RECORD_FIELDS)

_SCHEMA = (
    f"CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, verdict TEXT NOT NULL, {_RECORD_COLUMNS})",
    "CREATE TABLE approvals ("
    " id TEXT PRIMARY KEY, decision_id INTEGER NOT NULL UNIQUE REFERENCES decisions(id),"
    " status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','expired')),"
    " reasons TEXT NOT NULL, requested_at TEXT NOT NULL, expires_at TEXT NOT NULL,"
    " decided_at TEXT, decided_by TEXT, note TEXT, recheck_decision_id INTEGER UNIQUE REFERENCES decisions(id))",
    "CREATE TABLE guard_errors ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL, run_name TEXT, session_id TEXT,"
    " tool_name TEXT NOT NULL, call_id TEXT, arguments TEXT NOT NULL, error TEXT NOT NULL, detail TEXT,"
    " on_gate_error TEXT NOT NULL, verdict TEXT NOT NULL)",
    "CREATE TABLE unknown_tool_calls ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL, run_name TEXT, session_id TEXT,"
    " tool_name TEXT NOT NULL, call_id TEXT, arguments TEXT NOT NULL, on_unknown_tool TEXT NOT NULL,"
    " mode TEXT NOT NULL, verdict TEXT NOT NULL)",
    "CREATE TABLE events ("
    " seq INTEGER PRIMARY KEY AUTOINCREMENT,"
    " kind TEXT NOT NULL CHECK (kind IN ('decision','unknown_tool','guard_error')), ref_id INTEGER NOT NULL,"
    " executor TEXT NOT NULL CHECK (executor IN ('proxy','caller')),"
    " outcome TEXT CHECK (outcome IN"
    " ('waiting','executed','upstream_error','not_executed','rejected','expired','recheck_blocked')),"  # NULL은 "모른다"
    " recorded_at TEXT NOT NULL, UNIQUE (kind, ref_id))",
)


class StoreFileError(RuntimeError):
    """저장소로 쓸 수 없는 파일이다. 파일은 바꾸지 않았다."""


class ApprovalStateError(Exception):
    """승인 대기 중이 아닌 항목을 승인하거나 거절하려 했다."""


class OutcomeStateError(Exception):
    """적을 수 없는 처리 결과다 (이미 끝났거나, 승인되지 않았거나, 프록시가 실행하는 호출이 아니다)."""


class NotFoundError(KeyError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_time(moment: datetime) -> str:
    """저장하는 시각의 모양. 길이가 늘 같아서 글자열을 비교한 순서가 시간 순서와 같다."""
    if moment.tzinfo is None:
        raise ValueError("시간대가 없는 시각은 저장하지 않는다")
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class Saved:
    """호출 하나를 기록한 결과."""

    seq: int
    kind: str
    ref_id: int
    approval_id: str | None = None
    expires_at: str | None = None


def _inspect(conn: sqlite3.Connection, path: str) -> bool:
    """파일을 읽기만 해서 확인한다. 새 파일이면 True, 우리 파일이면 False, 쓸 수 없으면 StoreFileError."""
    # 한 문장으로 읽는다. 나눠 읽으면 그 사이에 다른 프로세스가 표를 만들었을 때 앞뒤가 다른 값을 본다
    names, app_id, version = conn.execute(
        "SELECT (SELECT json_group_array(name) FROM sqlite_master), a.application_id, v.user_version"
        " FROM pragma_application_id a, pragma_user_version v"
    ).fetchone()
    names = set(json.loads(names))
    if not names and app_id == version == 0:
        return True
    skeleton = app_id == version == 0 and {"decisions", "approvals"} <= names  # 버전을 적기 전의 형식 (2026-12-18)
    if skeleton or (app_id == APPLICATION_ID and version != SCHEMA_VERSION):
        raise StoreFileError(f"저장소 파일의 형식 버전이 {version}이다 (이 코드는 {SCHEMA_VERSION}). 옮기지 않으므로 새 파일을 쓴다: {path}")
    if app_id != APPLICATION_ID:
        raise StoreFileError(f"다른 프로그램의 SQLite 파일이다. 새 파일을 쓴다: {path}")
    have = [r[1] for r in conn.execute("PRAGMA table_info(decisions)")][2:]
    if have != RECORD_FIELDS:
        raise StoreFileError(f"decisions 표의 열이 DecisionRecord 필드와 다르다: {have} != {RECORD_FIELDS}: {path}")
    return False


class Store:
    def __init__(self, path: str | Path = ":memory:", *, clock: Callable[[], datetime] = utc_now):
        self._clock = clock
        self._lock = threading.Lock()
        name, memory = str(path), str(path) == ":memory:"
        try:
            if not memory and Path(path).exists():
                # 읽기 전용으로 먼저 본다. 그냥 열면 닫을 때 WAL을 합치면서 남의 파일을 바꿀 수 있다
                look = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_MS / 1000)
                try:
                    _inspect(look, name)
                finally:
                    look.close()
            # isolation_level=None: 파이썬이 트랜잭션을 몰래 시작하지 않는다
            self._conn = sqlite3.connect(name, check_same_thread=False, isolation_level=None)
        except sqlite3.Error as e:
            raise StoreFileError(f"저장소 파일을 열 수 없다 ({e}): {name}") from e
        try:
            self._conn.row_factory = sqlite3.Row
            self._conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            self._conn.execute("PRAGMA foreign_keys = ON")
            if _inspect(self._conn, name):
                with self._write():
                    if _inspect(self._conn, name):  # 다른 프로세스가 먼저 만들었을 수 있다
                        for statement in _SCHEMA:
                            self._conn.execute(statement)
                        self._conn.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            if not memory:
                self._use_wal(name)
        except sqlite3.Error as e:
            self._conn.close()
            raise StoreFileError(f"저장소 파일을 열 수 없다 ({e}): {name}") from e
        except BaseException:
            self._conn.close()
            raise

    def _use_wal(self, name: str) -> None:
        """WAL에서는 읽기와 쓰기가 서로 막지 않는다. 파일에 남는 설정이라 이미 WAL이면 바뀌는 것이 없다."""
        deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
        while True:
            try:
                mode = self._conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                break
            except sqlite3.OperationalError:  # 바꾸는 순간에 다른 프로세스가 쓰고 있으면 busy_timeout을 기다리지 않을 수 있다
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)
        if mode != "wal":
            raise StoreFileError(f"WAL을 켤 수 없다 (journal_mode={mode}). 로컬 디스크의 파일을 쓴다: {name}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def now(self) -> str:
        return format_time(self._clock())

    @contextmanager
    def _write(self) -> Iterator[str]:
        """쓰기 트랜잭션. 쓰기는 모두 이것을 거친다. 잠금을 얻은 뒤의 시각을 준다.

        IMMEDIATE로 시작해야 한다. 그냥 BEGIN이면 읽은 뒤 쓰려는 순간에 다른 프로세스와 겹쳤을 때
        busy_timeout을 기다리지 않고 바로 실패한다.
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.now()
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    def _read(self, sql: str, args: Any = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    # ---------------------------------------------------------------- 호출 하나의 기록

    def record_call(
        self, call: ToolCall, context: CheckRequestContext, outcome: CheckOutcome, config: ServiceConfig,
        *, executor: Executor, approval_timeout: float | None = None,
    ) -> Saved | None:
        """판정 결과 하나를 events 줄과 함께 한 트랜잭션으로 남긴다. 읽기 호출은 남기지 않는다 (None).

        승인 필요이면 approval_timeout초 뒤에 만료되는 승인 항목도 만든다. 프록시가 승인을 기다리지 않을 때는
        approval_timeout을 주지 않는다. 그러면 항목 없이 "실행하지 않음"으로 남는다.
        """
        parts = (outcome.record is not None, outcome.guard_error is not None, outcome.unknown_tool)
        if not any(parts):
            return None
        if sum(parts) != 1:
            raise ValueError("판정 결과 하나는 판정 기록, 게이트 오류, 모르는 도구 가운데 하나만 남긴다")
        waits = outcome.verdict is Verdict.NEEDS_APPROVAL and approval_timeout is not None
        if outcome.verdict is Verdict.NEEDS_APPROVAL and executor == "caller" and not waits:
            raise ValueError("HTTP로 받은 승인 필요 판정에는 만료 시간이 있어야 한다")
        if waits:
            state = "waiting"
        else:  # HTTP로 판정만 받은 호출은 실행됐는지 모른다. 프록시가 보낼 호출은 답이 온 뒤에 적는다
            state = "not_executed" if executor == "proxy" and outcome.verdict is not Verdict.ALLOW else None

        with self._write() as now:
            approval_id = expires_at = None
            if outcome.record is not None:
                kind, ref_id = "decision", self._insert_decision(outcome.record, outcome.verdict.value)
                if waits:
                    approval_id = uuid.uuid4().hex
                    expires_at = format_time(datetime.fromisoformat(now) + timedelta(seconds=approval_timeout))
                    self._insert("approvals", id=approval_id, decision_id=ref_id, status="pending",
                                 reasons=json.dumps(list(outcome.approval_reasons)), requested_at=now, expires_at=expires_at)
            else:
                common = {
                    "recorded_at": now, "run_name": context.run_name, "session_id": context.session_id, "tool_name": call.name,
                    "call_id": call.call_id, "arguments": json.dumps(thaw(call.arguments), ensure_ascii=False, default=str),
                    "verdict": outcome.verdict.value,
                }
                if outcome.guard_error is not None:
                    kind, ref_id = "guard_error", self._insert(
                        "guard_errors", **common, error=outcome.guard_error, detail=outcome.guard_error_detail,
                        on_gate_error=config.on_gate_error.value)
                else:
                    kind, ref_id = "unknown_tool", self._insert(
                        "unknown_tool_calls", **common, on_unknown_tool=config.on_unknown_tool.value, mode=config.mode.value)
            seq = self._insert("events", kind=kind, ref_id=ref_id, executor=executor, outcome=state, recorded_at=now)
        return Saved(seq, kind, ref_id, approval_id, expires_at)

    def record_result(self, seq: int, result: Result) -> None:
        """프록시가 실행한 호출의 결과를 적는다. 적을 수 있는 것은 두 경우뿐이다 (아니면 OutcomeStateError).

        - 승인이 필요 없던 호출: 아직 비어 있을 때 executed나 upstream_error.
        - 승인을 거친 호출: 승인 항목이 approved일 때. 기다리는 중이거나, 늦어서 비워진 뒤여도 받는다.
        """
        if result not in ("executed", "upstream_error", "recheck_blocked"):
            raise ValueError(f"프록시가 적는 결과가 아니다: {result}")
        approval = "SELECT 1 FROM approvals a WHERE events.kind = 'decision' AND a.decision_id = events.ref_id"
        with self._write():
            changed = self._conn.execute(
                "UPDATE events SET outcome = :result WHERE seq = :seq AND executor = 'proxy' AND ("
                f" (outcome IS NULL AND :result != 'recheck_blocked' AND NOT EXISTS ({approval}))"
                f" OR ((outcome IS NULL OR outcome = 'waiting') AND EXISTS ({approval} AND a.status = 'approved')))",
                {"result": result, "seq": seq},
            ).rowcount
            if changed == 0:
                row = self._conn.execute("SELECT executor, outcome FROM events WHERE seq = ?", (seq,)).fetchone()
                if row is None:
                    raise NotFoundError(seq)
                raise OutcomeStateError(f"{result}를 적을 수 없다 (executor={row['executor']}, outcome={row['outcome']})")

    def _insert(self, table: str, **values: Any) -> int:
        """트랜잭션 안에서만 부른다."""
        cur = self._conn.execute(
            f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})", list(values.values())
        )
        return int(cur.lastrowid)

    def _insert_decision(self, record: DecisionRecord, verdict: str) -> int:
        data = record.to_dict()
        values = {n: json.dumps(data[n], ensure_ascii=False, sort_keys=True) if n in _JSON_FIELDS else data[n] for n in RECORD_FIELDS}
        return self._insert("decisions", verdict=verdict, **{f'"{n}"': v for n, v in values.items()})

    # ---------------------------------------------------------------- 판정 기록

    @staticmethod
    def _record(row: sqlite3.Row) -> DecisionRecord:
        data: dict[str, Any] = {}
        for n in RECORD_FIELDS:
            v = row[n]
            if n in _JSON_FIELDS:
                v = json.loads(v)
            elif n in _BOOL_FIELDS:
                v = bool(v)
            data[n] = v
        return DecisionRecord.from_dict(data)

    def get_decision(self, decision_id: int) -> dict[str, Any]:
        rows = self._read("SELECT * FROM decisions WHERE id = ?", (decision_id,))
        if not rows:
            raise NotFoundError(decision_id)
        return {"id": rows[0]["id"], "verdict": rows[0]["verdict"], "record": self._record(rows[0])}

    def list_decisions(
        self,
        *,
        run_name: str | None = None,
        session_id: str | None = None,
        verdict: str | None = None,
        after_id: int = 0,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        where, args = ["id > ?"], [after_id]
        for col, value in (("run_name", run_name), ("sim_id", session_id), ("verdict", verdict)):
            if value is not None:
                where.append(f'"{col}" = ?')
                args.append(value)
        rows = self._read(f"SELECT * FROM decisions WHERE {' AND '.join(where)} ORDER BY id LIMIT ?", [*args, limit])
        return [{"id": r["id"], "verdict": r["verdict"], "record": self._record(r)} for r in rows]

    # ---------------------------------------------------------------- 승인 대기열

    _APPROVALS = "SELECT a.*, d.* FROM (SELECT id AS approval_id, rowid AS position, * FROM approvals) a JOIN decisions d ON d.id = a.decision_id"

    def _approval(self, row: sqlite3.Row) -> dict[str, Any]:
        out = {k: row[k] for k in ("approval_id", "decision_id", "status", "requested_at", "expires_at", "decided_at",
                                   "decided_by", "note", "recheck_decision_id")}
        return {**out, "reasons": json.loads(row["reasons"]), "record": self._record(row)}

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        self._expire_due()
        rows = self._read(f"{self._APPROVALS} WHERE a.approval_id = ?", (approval_id,))
        if not rows:
            raise NotFoundError(approval_id)
        return self._approval(rows[0])

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        self._expire_due()
        rows = self._read(f"{self._APPROVALS} WHERE ? IS NULL OR a.status = ? ORDER BY a.position", (status, status))
        return [self._approval(r) for r in rows]

    def decide_approval(self, approval_id: str, *, approve: bool, by: str, note: str | None = None) -> dict[str, Any]:
        """대기 중이고 만료되지 않은 승인을 한 번만 결정한다. 아니면 바꾸지 않는다 (ApprovalStateError)."""
        status = "approved" if approve else "rejected"
        with self._write() as now:
            changed = self._conn.execute(
                "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ?, note = ?"
                " WHERE id = ? AND status = 'pending' AND expires_at > ?",
                (status, now, by, note, approval_id, now),
            ).rowcount
            if changed:
                # 승인: 프록시는 기다렸다가 실행하고 결과를 적는다. HTTP로 받아 간 쪽이 실행하는지는 모른다
                self._settle(approval_id, "CASE executor WHEN 'proxy' THEN 'waiting' END" if approve else "'rejected'")
            else:
                self._expire_rows(now)
            row = self._conn.execute("SELECT status FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        # 오류는 트랜잭션 밖에서 낸다. 안에서 내면 위의 만료가 되돌아간다
        if row is None:
            raise NotFoundError(approval_id)
        if not changed:
            raise ApprovalStateError(f"승인 대기 중이 아니다: {row['status']}")
        return self.get_approval(approval_id)

    def expire_approval(self, approval_id: str) -> None:
        """기다리던 쪽이 끊겼을 때 바로 만료시킨다. 대기 중일 때만 된다 (ApprovalStateError)."""
        with self._write() as now:
            changed = self._conn.execute(
                "UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ? AND status = 'pending'", (now, approval_id)
            ).rowcount
            if not changed:
                row = self._conn.execute("SELECT status FROM approvals WHERE id = ?", (approval_id,)).fetchone()
                if row is None:
                    raise NotFoundError(approval_id)
                raise ApprovalStateError(f"승인 대기 중이 아니다: {row['status']}")
            self._settle(approval_id, "'expired'")

    def record_recheck(self, approval_id: str, record: DecisionRecord, verdict: str) -> int:
        """승인 뒤 다시 판정한 기록. events 줄을 만들지 않고 승인 항목에 잇는다. 승인된 항목에 한 번만 된다."""
        with self._write():
            decision_id = self._insert_decision(record, verdict)
            changed = self._conn.execute(
                "UPDATE approvals SET recheck_decision_id = ? WHERE id = ? AND status = 'approved' AND recheck_decision_id IS NULL",
                (decision_id, approval_id),
            ).rowcount
            if not changed:
                row = self._conn.execute("SELECT status FROM approvals WHERE id = ?", (approval_id,)).fetchone()
                if row is None:
                    raise NotFoundError(approval_id)
                raise ApprovalStateError(f"재판정을 이을 수 없다: {row['status']}")
        return decision_id

    def _settle(self, approval_id: str, outcome: str) -> None:
        """승인 항목의 상태를 바꾼 트랜잭션 안에서, 그 호출의 events 줄을 함께 바꾼다. outcome은 SQL 식이다."""
        changed = self._conn.execute(
            f"UPDATE events SET outcome = {outcome} WHERE kind = 'decision' AND outcome = 'waiting'"
            " AND ref_id = (SELECT decision_id FROM approvals WHERE id = ?)", (approval_id,)
        ).rowcount
        if changed != 1:
            raise OutcomeStateError(f"승인 항목과 이어진 events 줄이 기다리는 중이 아니다: {approval_id}")

    _DUE = ("a.expires_at <= :now AND e.kind = 'decision' AND e.ref_id = a.decision_id AND e.outcome = 'waiting'"
            " AND a.status IN ('pending', 'approved')")

    def _expire_due(self) -> None:
        """만료 시각이 지난 항목을 정리한다. 없으면 쓰지 않는다: 읽기가 다른 프로세스의 쓰기를 기다리지 않게 하기 위해서다."""
        if self._read(f"SELECT 1 FROM approvals a, events e WHERE {self._DUE} LIMIT 1", {"now": self.now()}):
            with self._write() as now:
                self._expire_rows(now)

    def _expire_rows(self, now: str) -> None:
        """대기 중이면 만료. 승인됐는데 프록시가 결과를 적지 않았으면 (죽었을 수 있다) 결과를 모른다고 비운다."""
        self._conn.execute(
            f"UPDATE events AS e SET outcome = CASE a.status WHEN 'pending' THEN 'expired' END FROM approvals a WHERE {self._DUE}",
            {"now": now},
        )
        self._conn.execute(
            "UPDATE approvals SET status = 'expired', decided_at = ? WHERE status = 'pending' AND expires_at <= ?", (now, now)
        )

    # ---------------------------------------------------------------- 최근 판정, 게이트 오류, 모르는 도구

    def list_activity(self, limit: int) -> list[dict[str, Any]]:
        """가장 최근 events를 일어난 순서로 준다. 게이트 오류의 자세한 내용은 넣지 않는다."""
        self._expire_due()
        rows = self._read(
            "SELECT e.*, a.id AS approval_id, d.gate_results, COALESCE(d.tool_name, u.tool_name, g.tool_name) AS tool,"
            " COALESCE(d.arguments, u.arguments, g.arguments) AS arguments, COALESCE(d.verdict, u.verdict, g.verdict) AS verdict"
            " FROM (SELECT * FROM events ORDER BY seq DESC LIMIT ?) e"
            " LEFT JOIN decisions d ON e.kind = 'decision' AND d.id = e.ref_id"
            " LEFT JOIN unknown_tool_calls u ON e.kind = 'unknown_tool' AND u.id = e.ref_id"
            " LEFT JOIN guard_errors g ON e.kind = 'guard_error' AND g.id = e.ref_id"
            " LEFT JOIN approvals a ON a.decision_id = d.id ORDER BY e.seq", (limit,))
        return [{
            **{k: r[k] for k in ("seq", "kind", "tool", "verdict", "outcome", "executor", "approval_id", "recorded_at")},
            "arguments": json.loads(r["arguments"]),
            "gates": [{"gate_id": g["gate_id"], "outcome": g["outcome"]} for g in json.loads(r["gate_results"] or "[]")],
        } for r in rows]

    def list_guard_errors(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._read("SELECT * FROM guard_errors ORDER BY id")]

    def list_unknown_tool_calls(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._read("SELECT * FROM unknown_tool_calls ORDER BY id")]
