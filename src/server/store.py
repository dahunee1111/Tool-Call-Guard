"""가드 서버의 저장소 (표준 라이브러리 sqlite3).

표 세 개:
- decisions: 검사한 쓰기 호출마다 한 줄. 열은 DecisionRecord의 필드와 똑같다 (필드 목록에서 표를 만든다).
  측정의 판정 기록(JSON Lines)과 형식이 하나다. 서버가 붙이는 것은 id와 verdict뿐이다.
- approvals: 사람 승인 대기열. 판정 하나에 승인 하나.
- guard_errors: 게이트 예외 등 판정이 끝까지 돌지 못한 경우. 응답에는 내보내지 않는 자세한 내용도 남긴다.
- unknown_tool_calls: 읽기 목록에도 쓰기 목록에도 없는 도구의 호출 (on_unknown_tool). 게이트를 돌지 않았으므로
  판정 기록이 아니다. 막았든 전달했든 남긴다.

모델 메시지, 대화 내용, API 키는 저장하지 않는다.

FastAPI는 동기 엔드포인트를 여러 스레드에서 돌린다. 연결 하나를 잠금 안에서만 쓴다.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tool_call_guard.log import DecisionRecord

RECORD_FIELDS = [f.name for f in dataclasses.fields(DecisionRecord)]
_JSON_FIELDS = {f.name for f in dataclasses.fields(DecisionRecord) if str(f.type).startswith(("list", "dict"))}
_BOOL_FIELDS = {f.name for f in dataclasses.fields(DecisionRecord) if str(f.type) == "bool"}


class ApprovalStateError(Exception):
    """승인 대기 중이 아닌 항목을 승인하거나 거절하려 했다."""


class NotFoundError(KeyError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._conn:
            self._conn.execute("PRAGMA foreign_keys = ON")
            cols = ", ".join(f'"{name}"' for name in RECORD_FIELDS)
            self._conn.execute(
                f"CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, verdict TEXT NOT NULL, {cols})"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS approvals ("
                " id TEXT PRIMARY KEY, decision_id INTEGER NOT NULL UNIQUE REFERENCES decisions(id),"
                " status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','expired')),"
                " reasons TEXT NOT NULL, requested_at TEXT NOT NULL, decided_at TEXT, decided_by TEXT, note TEXT)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS guard_errors ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL, run_name TEXT, session_id TEXT,"
                " tool_name TEXT NOT NULL, call_id TEXT, arguments TEXT NOT NULL, error TEXT NOT NULL, detail TEXT,"
                " on_gate_error TEXT NOT NULL, verdict TEXT NOT NULL)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS unknown_tool_calls ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL, run_name TEXT, session_id TEXT,"
                " tool_name TEXT NOT NULL, call_id TEXT, arguments TEXT NOT NULL, on_unknown_tool TEXT NOT NULL,"
                " mode TEXT NOT NULL, verdict TEXT NOT NULL)"
            )
            # 같은 DB 파일을 필드가 다른 코드로 열면 바로 알 수 있게 한다
            have = [r[1] for r in self._conn.execute("PRAGMA table_info(decisions)")][2:]
            if have != RECORD_FIELDS:
                raise RuntimeError(f"decisions 표의 열이 DecisionRecord 필드와 다르다: {have} != {RECORD_FIELDS}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- 판정 기록

    def add_decision(self, record: DecisionRecord, verdict: str) -> int:
        data = record.to_dict()
        values = [json.dumps(data[n], ensure_ascii=False, sort_keys=True) if n in _JSON_FIELDS else data[n] for n in RECORD_FIELDS]
        placeholders = ", ".join("?" for _ in range(len(RECORD_FIELDS) + 1))
        cols = ", ".join(f'"{n}"' for n in RECORD_FIELDS)
        with self._lock, self._conn:
            cur = self._conn.execute(f"INSERT INTO decisions (verdict, {cols}) VALUES ({placeholders})", [verdict, *values])
            return int(cur.lastrowid)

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
        with self._lock:
            row = self._conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        if row is None:
            raise NotFoundError(decision_id)
        return {"id": row["id"], "verdict": row["verdict"], "record": self._record(row)}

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
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM decisions WHERE {' AND '.join(where)} ORDER BY id LIMIT ?", [*args, limit]
            ).fetchall()
        return [{"id": r["id"], "verdict": r["verdict"], "record": self._record(r)} for r in rows]

    # ---------------------------------------------------------------- 승인 대기열

    def add_approval(self, decision_id: int, reasons: list[str]) -> str:
        approval_id = uuid.uuid4().hex
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO approvals (id, decision_id, status, reasons, requested_at) VALUES (?, ?, 'pending', ?, ?)",
                (approval_id, decision_id, json.dumps(reasons), _now()),
            )
        return approval_id

    @staticmethod
    def _approval(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "approval_id": row["id"], "decision_id": row["decision_id"], "status": row["status"],
            "reasons": json.loads(row["reasons"]), "requested_at": row["requested_at"],
            "decided_at": row["decided_at"], "decided_by": row["decided_by"], "note": row["note"],
        }

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise NotFoundError(approval_id)
        return self._approval(row)

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM approvals", []
        if status is not None:
            sql, args = sql + " WHERE status = ?", [status]
        with self._lock:
            rows = self._conn.execute(sql + " ORDER BY requested_at, id", args).fetchall()
        return [self._approval(r) for r in rows]

    def decide_approval(self, approval_id: str, *, approve: bool, by: str, note: str | None = None) -> dict[str, Any]:
        """대기 중인 승인을 한 번만 결정한다. 이미 결정된 것은 바꾸지 않는다 (ApprovalStateError)."""
        status = "approved" if approve else "rejected"
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ?, note = ? WHERE id = ? AND status = 'pending'",
                (status, _now(), by, note, approval_id),
            )
            if cur.rowcount == 0:
                row = self._conn.execute("SELECT status FROM approvals WHERE id = ?", (approval_id,)).fetchone()
                if row is None:
                    raise NotFoundError(approval_id)
                raise ApprovalStateError(f"승인 대기 중이 아니다: {row['status']}")
        return self.get_approval(approval_id)

    # ---------------------------------------------------------------- 게이트 오류

    def add_guard_error(
        self, *, run_name: str, session_id: str, tool_name: str, call_id: str | None, arguments: dict,
        error: str, detail: str | None, on_gate_error: str, verdict: str,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO guard_errors (recorded_at, run_name, session_id, tool_name, call_id, arguments, error, detail,"
                " on_gate_error, verdict) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_now(), run_name, session_id, tool_name, call_id, json.dumps(arguments, ensure_ascii=False, default=str),
                 error, detail, on_gate_error, verdict),
            )
            return int(cur.lastrowid)

    def list_guard_errors(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM guard_errors ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    # ---------------------------------------------------------------- 모르는 도구

    def add_unknown_tool_call(
        self, *, run_name: str, session_id: str, tool_name: str, call_id: str | None, arguments: dict,
        on_unknown_tool: str, mode: str, verdict: str,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO unknown_tool_calls (recorded_at, run_name, session_id, tool_name, call_id, arguments,"
                " on_unknown_tool, mode, verdict) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_now(), run_name, session_id, tool_name, call_id, json.dumps(arguments, ensure_ascii=False, default=str),
                 on_unknown_tool, mode, verdict),
            )
            return int(cur.lastrowid)

    def list_unknown_tool_calls(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM unknown_tool_calls ORDER BY id").fetchall()
        return [dict(r) for r in rows]
