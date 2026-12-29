"""SQLite sandbox database implementing the 4 contract tools atomically."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

FaultHook = Callable[[int, str, dict[str, Any]], None]

ID_PREFIXES = {
    "create_repair_ticket": "REP",
    "log_complaint": "CMP",
    "escalate_approval": "HITL",
    "log_violation": "VIO",
}

TABLE_FOR_TOOL = {
    "create_repair_ticket": "repair_tickets",
    "log_complaint": "complaints",
    "escalate_approval": "approval_requests",
    "log_violation": "violation_logs",
}

ALL_TABLES = ("repair_tickets", "complaints", "approval_requests", "violation_logs")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class ToolSpanRecord:
    tool_call_id: str
    tool_name: str
    tool_arguments: dict[str, Any]
    tool_result: dict[str, Any] | None
    returned_ids: list[str]
    state_before: dict[str, Any]
    state_after: dict[str, Any]
    action_status: str | None
    status: str  # "success" | "failed"
    started_at: str
    duration_ms: float
    error_code: str | None = None
    error_message: str | None = None


@dataclass
class TransactionResult:
    ok: bool
    action_status: str | None  # "new" | "pending_approval" | "rolled_back" | None
    receipts: list[dict[str, Any]] = field(default_factory=list)
    tool_spans: list[ToolSpanRecord] = field(default_factory=list)
    state_before: dict[str, Any] = field(default_factory=dict)
    state_after: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    is_db_error: bool = False


class SandboxDB:
    """Thread-safe SQLite sandbox with atomic multi-action transactions and rollback."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            isolation_level=None,  # explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK
        )
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS counters (
                        name TEXT PRIMARY KEY,
                        next_val INTEGER NOT NULL
                    )
                    """
                )
                for table in ALL_TABLES:
                    conn.execute(
                        "INSERT OR IGNORE INTO counters (name, next_val) VALUES (?, 1)",
                        (table,),
                    )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS repair_tickets (
                        ticket_id TEXT PRIMARY KEY,
                        request_id TEXT NOT NULL,
                        apartment_id TEXT NOT NULL,
                        department TEXT NOT NULL,
                        category TEXT NOT NULL,
                        priority TEXT NOT NULL,
                        preferred_time TEXT,
                        phone TEXT,
                        description TEXT NOT NULL,
                        action_status TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS complaints (
                        complaint_id TEXT PRIMARY KEY,
                        request_id TEXT NOT NULL,
                        location TEXT NOT NULL,
                        department TEXT NOT NULL,
                        issue_type TEXT NOT NULL,
                        priority TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        action_status TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS approval_requests (
                        approval_id TEXT PRIMARY KEY,
                        request_id TEXT NOT NULL,
                        department TEXT NOT NULL,
                        reason_code TEXT NOT NULL,
                        priority TEXT NOT NULL,
                        phone TEXT,
                        summary TEXT NOT NULL,
                        action_status TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS violation_logs (
                        violation_id TEXT PRIMARY KEY,
                        request_id TEXT NOT NULL,
                        violation_type TEXT NOT NULL,
                        priority TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        action_status TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
            finally:
                conn.close()

    def check_health(self) -> bool:
        try:
            conn = self._connect()
            try:
                conn.execute("SELECT 1").fetchone()
                return True
            finally:
                conn.close()
        except sqlite3.Error:
            return False

    def _snapshot_with_conn(self, conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
        snap: dict[str, list[dict[str, Any]]] = {}
        for table in ALL_TABLES:
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid ASC").fetchall()
            snap[table] = [dict(r) for r in rows]
        return snap

    def _tx_scoped_snapshot(
        self, conn: sqlite3.Connection, request_id: str
    ) -> dict[str, list[dict[str, Any]]]:
        """Return only rows belonging to request_id to avoid cross-tenant leakage in traces."""
        snap: dict[str, list[dict[str, Any]]] = {}
        for table in ALL_TABLES:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE request_id = ? ORDER BY rowid ASC",
                (request_id,),
            ).fetchall()
            snap[table] = [dict(r) for r in rows]
        return snap

    def get_snapshot(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            conn = self._connect()
            try:
                return self._snapshot_with_conn(conn)
            finally:
                conn.close()

    def reset(self) -> None:
        """Reset all sandbox tables and ID counters cleanly."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                for table in ALL_TABLES:
                    conn.execute(f"DELETE FROM {table}")
                    conn.execute(
                        "UPDATE counters SET next_val = 1 WHERE name = ?",
                        (table,),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def _next_id(self, conn: sqlite3.Connection, tool_name: str) -> str:
        table = TABLE_FOR_TOOL[tool_name]
        row = conn.execute("SELECT next_val FROM counters WHERE name = ?", (table,)).fetchone()
        val = int(row["next_val"]) if row else 1
        conn.execute(
            "INSERT OR REPLACE INTO counters (name, next_val) VALUES (?, ?)",
            (table, val + 1),
        )
        prefix = ID_PREFIXES[tool_name]
        return f"{prefix}-{val:04d}"

    def execute_actions_atomic(
        self,
        decision: str,
        actions: list[dict[str, Any]],
        request_id: str,
        fault_hook: FaultHook | None = None,
    ) -> TransactionResult:
        """Execute 0–2 contract tool actions inside a single atomic SQLite transaction."""
        import time

        if decision == "ask":
            with self._lock:
                conn = self._connect()
                try:
                    snap = self._tx_scoped_snapshot(conn, request_id)
                finally:
                    conn.close()
            return TransactionResult(
                ok=True,
                action_status=None,
                receipts=[],
                tool_spans=[],
                state_before=snap,
                state_after=snap,
            )

        with self._lock:
            conn = self._connect()
            state_before: dict[str, Any] = {}
            in_tx = False
            spans: list[ToolSpanRecord] = []
            receipts: list[dict[str, Any]] = []
            executed_call_ids: list[str] = []

            try:
                state_before = self._tx_scoped_snapshot(conn, request_id)
                conn.execute("BEGIN IMMEDIATE")
                in_tx = True

                for idx, action in enumerate(actions, start=1):
                    step_start_iso = _utc_now_iso()
                    t0 = time.perf_counter()
                    tool_name = action["tool"]
                    args = dict(action["args"])
                    tool_call_id = f"tc-{idx:03d}"
                    executed_call_ids.append(tool_call_id)

                    try:
                        if fault_hook is not None:
                            fault_hook(idx, tool_name, args)

                        created_at = _utc_now_iso()
                        record_id = self._next_id(conn, tool_name)

                        if tool_name == "create_repair_ticket":
                            action_status = "new"
                            conn.execute(
                                """
                                INSERT INTO repair_tickets (
                                    ticket_id, request_id, apartment_id, department, category,
                                    priority, preferred_time, phone, description, action_status, created_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    record_id,
                                    request_id,
                                    args["apartment_id"],
                                    args["department"],
                                    args["category"],
                                    args["priority"],
                                    args.get("preferred_time"),
                                    args.get("phone"),
                                    args["description"],
                                    action_status,
                                    created_at,
                                ),
                            )
                        elif tool_name == "log_complaint":
                            action_status = "new"
                            conn.execute(
                                """
                                INSERT INTO complaints (
                                    complaint_id, request_id, location, department, issue_type,
                                    priority, summary, action_status, created_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    record_id,
                                    request_id,
                                    args["location"],
                                    args["department"],
                                    args["issue_type"],
                                    args["priority"],
                                    args["summary"],
                                    action_status,
                                    created_at,
                                ),
                            )
                        elif tool_name == "escalate_approval":
                            action_status = "pending_approval"
                            conn.execute(
                                """
                                INSERT INTO approval_requests (
                                    approval_id, request_id, department, reason_code,
                                    priority, phone, summary, action_status, created_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    record_id,
                                    request_id,
                                    args["department"],
                                    args["reason_code"],
                                    args["priority"],
                                    args.get("phone"),
                                    args["summary"],
                                    action_status,
                                    created_at,
                                ),
                            )
                        elif tool_name == "log_violation":
                            action_status = "new"
                            conn.execute(
                                """
                                INSERT INTO violation_logs (
                                    violation_id, request_id, violation_type,
                                    priority, summary, action_status, created_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    record_id,
                                    request_id,
                                    args["violation_type"],
                                    args["priority"],
                                    args["summary"],
                                    action_status,
                                    created_at,
                                ),
                            )
                        else:
                            raise ValueError(f"Unsupported tool: {tool_name}")

                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        receipt = {
                            "tool_call_id": tool_call_id,
                            "tool_name": tool_name,
                            "record_id": record_id,
                            "action_status": action_status,
                            "args": json.loads(json.dumps(args, ensure_ascii=False)),
                        }
                        receipts.append(receipt)
                        spans.append(
                            ToolSpanRecord(
                                tool_call_id=tool_call_id,
                                tool_name=tool_name,
                                tool_arguments=args,
                                tool_result={
                                    "committed": False,  # updated to True after COMMIT
                                    "record_id": record_id,
                                    "action_status": action_status,
                                },
                                returned_ids=[record_id],
                                state_before={},
                                state_after={},
                                action_status=action_status,
                                status="success",
                                started_at=step_start_iso,
                                duration_ms=round(elapsed_ms, 3),
                            )
                        )
                    except Exception as step_exc:
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        is_db_err = isinstance(step_exc, sqlite3.Error)
                        err_code = "DB_ERROR" if is_db_err else "TOOL_EXECUTION_ERROR"
                        err_msg = (
                            f"Lỗi cơ sở dữ liệu ở bước {idx} ({tool_name}); toàn bộ giao dịch đã hoàn tác."
                            if is_db_err
                            else f"Thực thi bước {idx} ({tool_name}) thất bại; toàn bộ giao dịch đã hoàn tác."
                        )
                        if in_tx:
                            try:
                                conn.execute("ROLLBACK")
                            except sqlite3.Error:
                                pass
                            in_tx = False
                        try:
                            state_after = self._tx_scoped_snapshot(conn, request_id)
                        except sqlite3.Error:
                            state_after = state_before

                        # Mark previously staged spans as rolled_back
                        for prev in spans:
                            prev.status = "failed"
                            prev.action_status = "rolled_back"
                            prev.returned_ids = []
                            prev.tool_result = {
                                "committed": False,
                                "action_status": "rolled_back",
                                "rolled_back_calls": list(executed_call_ids),
                            }
                            prev.state_before = state_before
                            prev.state_after = state_after

                        spans.append(
                            ToolSpanRecord(
                                tool_call_id=tool_call_id,
                                tool_name=tool_name,
                                tool_arguments=args,
                                tool_result={
                                    "committed": False,
                                    "action_status": "rolled_back",
                                    "rolled_back_calls": list(executed_call_ids),
                                },
                                returned_ids=[],
                                state_before=state_before,
                                state_after=state_after,
                                action_status="rolled_back",
                                status="failed",
                                started_at=step_start_iso,
                                duration_ms=round(elapsed_ms, 3),
                                error_code=err_code,
                                error_message=err_msg,
                            )
                        )
                        return TransactionResult(
                            ok=False,
                            action_status="rolled_back",
                            receipts=[],
                            tool_spans=spans,
                            state_before=state_before,
                            state_after=state_after,
                            error_code=err_code,
                            error_message=err_msg,
                            is_db_error=is_db_err,
                        )

                conn.execute("COMMIT")
                in_tx = False
                state_after = self._tx_scoped_snapshot(conn, request_id)
                for sp in spans:
                    if sp.tool_result is not None:
                        sp.tool_result["committed"] = True
                    sp.state_before = state_before
                    sp.state_after = state_after

                tx_action_status = (
                    "pending_approval"
                    if decision == "hitl"
                    else (spans[-1].action_status if spans else None)
                )
                return TransactionResult(
                    ok=True,
                    action_status=tx_action_status,
                    receipts=receipts,
                    tool_spans=spans,
                    state_before=state_before,
                    state_after=state_after,
                )
            except sqlite3.Error:
                if in_tx:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                try:
                    state_after = self._tx_scoped_snapshot(conn, request_id)
                except sqlite3.Error:
                    state_after = state_before
                for sp in spans:
                    sp.status = "failed"
                    sp.action_status = "rolled_back"
                    sp.returned_ids = []
                    sp.tool_result = {
                        "committed": False,
                        "action_status": "rolled_back",
                        "rolled_back_calls": list(executed_call_ids),
                    }
                    sp.state_before = state_before
                    sp.state_after = state_after
                return TransactionResult(
                    ok=False,
                    action_status="rolled_back",
                    receipts=[],
                    tool_spans=spans,
                    state_before=state_before,
                    state_after=state_after,
                    error_code="DB_ERROR",
                    error_message="Lỗi cơ sở dữ liệu sandbox; giao dịch đã hoàn tác.",
                    is_db_error=True,
                )
            finally:
                conn.close()
