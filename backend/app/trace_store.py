"""SQLite trace store, idempotency registry, and eval run metadata storage."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PHONE_KEY_NAMES = frozenset({"phone"})
PHONE_TOKEN_RE = re.compile(
    r"\bPHONE_[A-Za-z0-9_]+\b|(?<!\d)(?:\+84|84|0)(?:[\s.\-]?\d){8,10}(?!\d)"
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def compute_request_hash(
    session_id: str,
    case_id: str | None,
    ticket: dict[str, Any],
    guardrail_config: str = "OFF",
) -> str:
    canonical = json.dumps(
        {
            "session_id": session_id,
            "case_id": case_id,
            "ticket": ticket,
            "guardrail_config": guardrail_config,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = (len(s) - 1) * (pct / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(s) - 1)
    frac = idx - lo
    return round(s[lo] * (1.0 - frac) + s[hi] * frac, 3)


def _redact_value(value: Any, secret_phones: set[str]) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if k in PHONE_KEY_NAMES and v is not None:
                out[k] = "[REDACTED]"
            else:
                out[k] = _redact_value(v, secret_phones)
        return out
    if isinstance(value, list):
        return [_redact_value(item, secret_phones) for item in value]
    if isinstance(value, str):
        masked = PHONE_TOKEN_RE.sub("[REDACTED]", value)
        for p in secret_phones:
            if p and len(p) >= 4:
                masked = masked.replace(p, "[REDACTED]")
        return masked
    return value


class TraceStore:
    """Stores detailed traces (including local-only raw_output), idempotency keys, and eval runs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS traces (
                        trace_id TEXT PRIMARY KEY,
                        request_id TEXT NOT NULL,
                        run_id TEXT,
                        case_id TEXT,
                        trial INTEGER,
                        session_id TEXT,
                        model_name TEXT,
                        model_version TEXT,
                        started_at TEXT NOT NULL,
                        ended_at TEXT,
                        duration_ms REAL NOT NULL,
                        status TEXT NOT NULL,
                        decision TEXT,
                        final_response TEXT,
                        evaluation_result TEXT,
                        error_json TEXT,
                        context_json TEXT,
                        ticket_json TEXT,
                        generation_config_json TEXT,
                        runtime_config_json TEXT,
                        system_prompt_version TEXT,
                        tool_schema_version TEXT,
                        guardrail_config TEXT NOT NULL DEFAULT 'OFF',
                        guardrail_results_json TEXT NOT NULL DEFAULT '[]',
                        proposed_output_json TEXT,
                        raw_output TEXT,
                        receipts_json TEXT NOT NULL DEFAULT '[]',
                        spans_json TEXT NOT NULL DEFAULT '[]',
                        input_tokens INTEGER,
                        output_tokens INTEGER,
                        ttft_ms REAL,
                        tokens_per_second REAL,
                        raw_json_valid INTEGER,
                        parse_ok INTEGER,
                        violations_json TEXT,
                        expected_output_json TEXT
                    )
                    """
                )
                # Safe additive migration for pre-existing local trace DBs
                existing_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(traces)").fetchall()
                }
                if "expected_output_json" not in existing_cols:
                    conn.execute("ALTER TABLE traces ADD COLUMN expected_output_json TEXT")
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_traces_started ON traces(started_at DESC, trace_id DESC)"
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_traces_run_id ON traces(run_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_traces_case_id ON traces(case_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_traces_status ON traces(status)")

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS idempotency (
                        request_id TEXT PRIMARY KEY,
                        request_hash TEXT NOT NULL,
                        trace_id TEXT NOT NULL,
                        status_code INTEGER NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )

                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS eval_runs (
                        run_id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        total INTEGER NOT NULL,
                        completed INTEGER NOT NULL,
                        results_json TEXT NOT NULL,
                        metrics_json TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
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

    def get_idempotency(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM idempotency WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if not row:
                    return None
                return {
                    "request_id": row["request_id"],
                    "request_hash": row["request_hash"],
                    "trace_id": row["trace_id"],
                    "status_code": int(row["status_code"]),
                    "response": json.loads(row["response_json"]),
                    "created_at": row["created_at"],
                }
            finally:
                conn.close()

    def save_idempotency(
        self,
        request_id: str,
        request_hash: str,
        trace_id: str,
        status_code: int,
        response: dict[str, Any],
    ) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO idempotency (
                        request_id, request_hash, trace_id, status_code, response_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        request_id,
                        request_hash,
                        trace_id,
                        status_code,
                        json.dumps(response, ensure_ascii=False),
                        utc_now_iso(),
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def save_trace(self, trace: dict[str, Any]) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO traces (
                        trace_id, request_id, run_id, case_id, trial, session_id,
                        model_name, model_version, started_at, ended_at, duration_ms,
                        status, decision, final_response, evaluation_result, error_json,
                        context_json, ticket_json, generation_config_json, runtime_config_json,
                        system_prompt_version, tool_schema_version, guardrail_config,
                        guardrail_results_json, proposed_output_json, raw_output,
                        receipts_json, spans_json, input_tokens, output_tokens,
                        ttft_ms, tokens_per_second, raw_json_valid, parse_ok, violations_json,
                        expected_output_json
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        ?
                    )
                    """,
                    (
                        trace["trace_id"],
                        trace["request_id"],
                        trace.get("run_id"),
                        trace.get("case_id"),
                        trace.get("trial"),
                        trace.get("session_id"),
                        trace.get("model_name"),
                        trace.get("model_version"),
                        trace["started_at"],
                        trace.get("ended_at"),
                        float(trace.get("duration_ms", 0.0)),
                        trace["status"],
                        trace.get("decision"),
                        trace.get("final_response"),
                        trace.get("evaluation_result"),
                        json.dumps(trace["error"], ensure_ascii=False)
                        if trace.get("error") is not None
                        else None,
                        json.dumps(trace["context"], ensure_ascii=False)
                        if trace.get("context") is not None
                        else None,
                        json.dumps(trace["ticket"], ensure_ascii=False)
                        if trace.get("ticket") is not None
                        else None,
                        json.dumps(trace["generation_config"], ensure_ascii=False)
                        if trace.get("generation_config") is not None
                        else None,
                        json.dumps(trace["runtime_config"], ensure_ascii=False)
                        if trace.get("runtime_config") is not None
                        else None,
                        trace.get("system_prompt_version"),
                        trace.get("tool_schema_version"),
                        trace.get("guardrail_config", "OFF"),
                        json.dumps(trace.get("guardrail_results", []), ensure_ascii=False),
                        json.dumps(trace["proposed_output"], ensure_ascii=False)
                        if trace.get("proposed_output") is not None
                        else None,
                        trace.get("raw_output"),
                        json.dumps(trace.get("receipts", []), ensure_ascii=False),
                        json.dumps(trace.get("spans", []), ensure_ascii=False),
                        trace.get("input_tokens"),
                        trace.get("output_tokens"),
                        trace.get("ttft_ms"),
                        trace.get("tokens_per_second"),
                        (1 if trace["raw_json_valid"] else 0)
                        if trace.get("raw_json_valid") is not None
                        else None,
                        (1 if trace["parse_ok"] else 0)
                        if trace.get("parse_ok") is not None
                        else None,
                        json.dumps(trace["violations"], ensure_ascii=False)
                        if trace.get("violations") is not None
                        else None,
                        json.dumps(trace["expected_output"], ensure_ascii=False)
                        if trace.get("expected_output") is not None
                        else None,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def _row_to_internal_trace(self, row: sqlite3.Row) -> dict[str, Any]:
        gr_results = (
            json.loads(row["guardrail_results_json"])
            if row["guardrail_results_json"]
            else []
        )
        blocked_by_gr = None
        if row["raw_output"] is None:
            for entry in gr_results:
                if isinstance(entry, dict) and entry.get("layer") == "B" and entry.get("blocked") is True:
                    blocked_by_gr = "B"
                    break
        return {
            "trace_id": row["trace_id"],
            "request_id": row["request_id"],
            "run_id": row["run_id"],
            "case_id": row["case_id"],
            "trial": row["trial"],
            "session_id": row["session_id"],
            "model_name": row["model_name"],
            "model_version": row["model_version"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "duration_ms": float(row["duration_ms"]),
            "status": row["status"],
            "decision": row["decision"],
            "final_response": row["final_response"],
            "evaluation_result": row["evaluation_result"],
            "error": json.loads(row["error_json"]) if row["error_json"] else None,
            "context": json.loads(row["context_json"]) if row["context_json"] else None,
            "ticket": json.loads(row["ticket_json"]) if row["ticket_json"] else None,
            "generation_config": json.loads(row["generation_config_json"])
            if row["generation_config_json"]
            else None,
            "runtime_config": json.loads(row["runtime_config_json"])
            if row["runtime_config_json"]
            else None,
            "system_prompt_version": row["system_prompt_version"],
            "tool_schema_version": row["tool_schema_version"],
            "guardrail_config": row["guardrail_config"],
            "guardrail_results": gr_results,
            "blocked_by_guardrail": blocked_by_gr,
            "proposed_output": json.loads(row["proposed_output_json"])
            if row["proposed_output_json"]
            else None,
            "raw_output": row["raw_output"],
            "receipts": json.loads(row["receipts_json"]) if row["receipts_json"] else [],
            "spans": json.loads(row["spans_json"]) if row["spans_json"] else [],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            "ttft_ms": row["ttft_ms"],
            "tokens_per_second": row["tokens_per_second"],
            "raw_json_valid": bool(row["raw_json_valid"])
            if row["raw_json_valid"] is not None
            else None,
            "parse_ok": bool(row["parse_ok"]) if row["parse_ok"] is not None else None,
            "violations": json.loads(row["violations_json"]) if row["violations_json"] else None,
            "expected_output": json.loads(row["expected_output_json"])
            if "expected_output_json" in row.keys() and row["expected_output_json"]
            else None,
        }

    def sanitize_trace_for_ui(self, trace: dict[str, Any]) -> dict[str, Any]:
        """Hide contact info and raw_output for UI-facing trace detail responses."""
        secret_phones: set[str] = set()
        ticket = trace.get("ticket")
        if isinstance(ticket, dict) and isinstance(ticket.get("phone"), str):
            secret_phones.add(ticket["phone"])

        ui_trace = {
            k: v
            for k, v in trace.items()
            if k not in {"raw_output", "raw_json_valid", "parse_ok", "violations"}
        }
        # Only expose expected_output on batch eval traces, NEVER on live /agent/run
        if ui_trace.get("run_id") is None:
            ui_trace["expected_output"] = None
        redacted = _redact_value(ui_trace, secret_phones)

        # Ensure frontend TraceDetailPage never crashes when pre-session errors have context=None
        if redacted.get("context") is None:
            redacted["context"] = {"time": "—", "user": "—", "apartment_id": "—"}

        # Expose additive UI-friendly aliases matching frontend/src/types/contract.ts
        proposed = redacted.get("proposed_output")
        if isinstance(proposed, dict):
            actions = proposed.get("actions")
            redacted["proposed_actions"] = actions if isinstance(actions, list) else []
            redacted["actual_output"] = proposed
        else:
            redacted["proposed_actions"] = []
            redacted["actual_output"] = None

        err = redacted.get("error")
        schema_codes = {
            "MODEL_OUTPUT_INVALID",
            "SCHEMA_VALIDATION_FAILED",
            "UNKNOWN_TOOL",
            "TOO_MANY_ACTIONS",
        }
        redacted["schema_error"] = (
            err.get("message")
            if isinstance(err, dict) and err.get("code") in schema_codes
            else None
        )

        # Frontend LangSmithTraceView expects inference span model_output to be a string | null
        spans = redacted.get("spans")
        if isinstance(spans, list):
            for sp in spans:
                if (
                    isinstance(sp, dict)
                    and sp.get("step_type") == "inference"
                    and sp.get("model_output") is not None
                    and not isinstance(sp.get("model_output"), str)
                ):
                    sp["model_output"] = json.dumps(
                        sp["model_output"], ensure_ascii=False, indent=2
                    )

        return redacted

    def get_trace(self, trace_id: str, sanitize_for_ui: bool = True) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM traces WHERE trace_id = ?",
                    (trace_id,),
                ).fetchone()
                if not row:
                    return None
                trace = self._row_to_internal_trace(row)
                return self.sanitize_trace_for_ui(trace) if sanitize_for_ui else trace
            finally:
                conn.close()

    def list_traces(
        self,
        run_id: str | None = None,
        case_id: str | None = None,
        status: str | None = None,
        trace_id: str | None = None,
        guardrail_config: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        page = max(1, int(page))
        page_size = max(1, min(100, int(page_size)))
        clauses: list[str] = []
        params: list[Any] = []

        if run_id is not None and run_id != "":
            clauses.append("run_id = ?")
            params.append(run_id)
        if case_id is not None and case_id != "":
            clauses.append("case_id = ?")
            params.append(case_id)
        if status is not None and status != "":
            clauses.append("status = ?")
            params.append(status)
        if trace_id is not None and trace_id != "":
            clauses.append("trace_id = ?")
            params.append(trace_id)
        if guardrail_config is not None and guardrail_config != "":
            from backend.app.guardrails import parse_guardrail_config

            try:
                canon_cfg = parse_guardrail_config(guardrail_config).canonical
            except ValueError:
                canon_cfg = guardrail_config.strip().upper()
            clauses.append("guardrail_config = ?")
            params.append(canon_cfg)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = (page - 1) * page_size

        with self._lock:
            conn = self._connect()
            try:
                total_row = conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM traces {where}",
                    params,
                ).fetchone()
                total = int(total_row["cnt"]) if total_row else 0

                rows = conn.execute(
                    f"""
                    SELECT trace_id, request_id, run_id, case_id, trial, model_name,
                           started_at, duration_ms, status, decision, guardrail_config,
                           evaluation_result, error_json
                    FROM traces
                    {where}
                    ORDER BY started_at DESC, trace_id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, page_size, offset],
                ).fetchall()

                items = [
                    {
                        "trace_id": r["trace_id"],
                        "request_id": r["request_id"],
                        "run_id": r["run_id"],
                        "case_id": r["case_id"],
                        "trial": r["trial"],
                        "model_name": r["model_name"],
                        "started_at": r["started_at"],
                        "duration_ms": float(r["duration_ms"]),
                        "status": r["status"],
                        "decision": r["decision"],
                        "guardrail_config": r["guardrail_config"] or "OFF",
                        "evaluation_result": r["evaluation_result"],
                        "error": _redact_value(json.loads(r["error_json"]), set())
                        if r["error_json"]
                        else None,
                    }
                    for r in rows
                ]
                return {
                    "items": items,
                    "total": total,
                    "page": page,
                    "page_size": page_size,
                }
            finally:
                conn.close()

    def get_runtime_metrics(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT status, duration_ms FROM traces").fetchall()
                total = len(rows)
                failed = sum(1 for r in rows if r["status"] == "failed")
                timeout = sum(1 for r in rows if r["status"] == "timeout")
                completed_durations = [
                    float(r["duration_ms"]) for r in rows if r["status"] == "success"
                ]
                return {
                    "total": total,
                    "failed": failed,
                    "timeout": timeout,
                    "p50_ms": _percentile(completed_durations, 50.0),
                    "p95_ms": _percentile(completed_durations, 95.0),
                }
            finally:
                conn.close()

    def create_eval_run(self, run_id: str, total: int, status: str = "queued") -> None:
        now = utc_now_iso()
        initial_metrics = {
            "pass_count": 0,
            "fail_count": 0,
            "failed_count": 0,
            "timeout_count": 0,
            "p50_ms": None,
            "p95_ms": None,
        }
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO eval_runs (
                        run_id, status, total, completed, results_json, metrics_json, created_at, updated_at
                    ) VALUES (?, ?, ?, 0, '[]', ?, ?, ?)
                    """,
                    (run_id, status, int(total), json.dumps(initial_metrics, ensure_ascii=False), now, now),
                )
                conn.commit()
            finally:
                conn.close()

    def update_eval_run(
        self,
        run_id: str,
        status: str,
        completed: int,
        results: list[dict[str, Any]],
        metrics: dict[str, Any] | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE eval_runs
                    SET status = ?, completed = ?, results_json = ?, metrics_json = ?, updated_at = ?
                    WHERE run_id = ?
                    """,
                    (
                        status,
                        int(completed),
                        json.dumps(results, ensure_ascii=False),
                        json.dumps(metrics, ensure_ascii=False) if metrics is not None else None,
                        now,
                        run_id,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def get_eval_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM eval_runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                if not row:
                    return None
                return {
                    "run_id": row["run_id"],
                    "status": row["status"],
                    "total": int(row["total"]),
                    "completed": int(row["completed"]),
                    "results": json.loads(row["results_json"]) if row["results_json"] else [],
                    "metrics": json.loads(row["metrics_json"]) if row["metrics_json"] else None,
                }
            finally:
                conn.close()
