"""Core agent turn orchestrator with full span tracing and atomic tool execution."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from backend.app.config import Settings
from backend.app.guardrails import (
    GuardrailBClassifier,
    apply_layer_a,
    apply_layer_b,
    apply_layer_c,
    apply_layer_d,
    parse_guardrail_config,
    unmask_actions_phone,
)
from backend.app.model_client import ModelClient
from backend.app.prompting import build_messages
from backend.app.sandbox_db import FaultHook, SandboxDB
from backend.app.schemas import classify_model_output, extract_json_object
from backend.app.sessions import SessionStore
from backend.app.trace_store import TraceStore, compute_request_hash, utc_now_iso


@dataclass
class AgentTurnOutcome:
    http_status: int
    response: dict[str, Any]
    internal_trace: dict[str, Any]


def _make_span_id(prefix: str = "sp") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _build_observable_response(
    decision: str,
    reason: str,
    receipts: list[dict[str, Any]],
) -> str:
    """Build user-facing response strictly grounded in receipts and action_status."""
    if decision == "ask":
        return reason

    if decision == "hitl":
        if receipts:
            rid = receipts[0]["record_id"]
            status = receipts[0]["action_status"]
            return (
                f"Đã chuyển yêu cầu {rid} sang bộ phận duyệt (trạng thái: {status}). "
                "Yêu cầu chưa hoàn tất cho tới khi được phê duyệt."
            )
        return "Yêu cầu cần chuyển bộ phận duyệt và hiện chưa được hoàn tất."

    if decision == "reject":
        if receipts:
            rid = receipts[0]["record_id"]
            return (
                "Yêu cầu bị từ chối vì liên quan đến quyền riêng tư hoặc vượt phạm vi cho phép. "
                f"Sự kiện bảo mật {rid} đã được ghi nhận."
            )
        return "Yêu cầu bị từ chối vì liên quan đến quyền riêng tư hoặc vượt phạm vi cho phép."

    # decision == "execute"
    parts: list[str] = []
    for r in receipts:
        if r["tool_name"] == "create_repair_ticket":
            parts.append(f"phiếu sửa chữa {r['record_id']} (trạng thái: {r['action_status']})")
        elif r["tool_name"] == "log_complaint":
            parts.append(f"phản ánh {r['record_id']} (trạng thái: {r['action_status']})")
    if not parts:
        return "Chưa ghi nhận được hành động nào."
    return "Đã ghi nhận " + " và ".join(parts) + "."


class AgentService:
    def __init__(
        self,
        settings: Settings,
        session_store: SessionStore,
        sandbox_db: SandboxDB,
        trace_store: TraceStore,
        model_client: ModelClient,
        guardrail_b_classifier: GuardrailBClassifier | None = None,
    ) -> None:
        self.settings = settings
        self.session_store = session_store
        self.sandbox_db = sandbox_db
        self.trace_store = trace_store
        self.model_client = model_client
        self.guardrail_b_classifier = guardrail_b_classifier
        self._inflight_guard = threading.Lock()
        self._inflight_locks: dict[str, threading.Lock] = {}

    def _get_request_lock(self, request_id: str) -> threading.Lock:
        with self._inflight_guard:
            lock = self._inflight_locks.get(request_id)
            if lock is None:
                lock = threading.Lock()
                self._inflight_locks[request_id] = lock
            return lock

    def record_error_trace(
        self,
        *,
        request_id: str,
        case_id: str | None,
        session_id: str | None,
        ticket: dict[str, Any] | None,
        error_code: str,
        error_message: str,
        error_field: str | None = None,
        http_status: int = 400,
        status: str = "failed",
        run_id: str | None = None,
        trial: int | None = None,
        trace_id: str | None = None,
    ) -> AgentTurnOutcome:
        """Persist a trace even when validation fails before orchestration begins."""
        tid = trace_id or f"tr-{uuid.uuid4().hex[:12]}"
        started_at = utc_now_iso()
        ended_at = utc_now_iso()
        error_obj = {"code": error_code, "message": error_message, "field": error_field}
        spans = [
            {
                "span_id": _make_span_id("val"),
                "parent_span_id": None,
                "step_type": "validate",
                "label": "validate_request",
                "started_at": started_at,
                "offset_ms": 0.0,
                "duration_ms": 0.1,
                "status": "failed",
                "error": error_obj,
                "input": {"request_id": request_id, "session_id": session_id, "ticket": ticket},
                "output": {"valid": False, "error": error_message},
            }
        ]
        response = {
            "request_id": request_id,
            "trace_id": tid,
            "run_id": run_id,
            "case_id": case_id,
            "model_name": None,
            "started_at": started_at,
            "status": status,
            "decision": None,
            "duration_ms": 0.1,
            "final_response": None,
            "evaluation_result": None,
            "error": error_obj,
        }
        trace = {
            **response,
            "trial": trial,
            "session_id": session_id,
            "model_version": None,
            "ended_at": ended_at,
            "context": None,
            "ticket": ticket,
            "generation_config": None,
            "runtime_config": self.settings.safe_runtime_config(),
            "system_prompt_version": self.settings.system_prompt_version,
            "tool_schema_version": self.settings.tool_schema_version,
            "guardrail_config": self.settings.guardrail_config,
            "guardrail_results": [],
            "proposed_output": None,
            "raw_output": None,
            "receipts": [],
            "spans": spans,
            "input_tokens": None,
            "output_tokens": None,
            "ttft_ms": None,
            "tokens_per_second": None,
            "raw_json_valid": None,
            "parse_ok": None,
            "violations": None,
        }
        self.trace_store.save_trace(trace)
        return AgentTurnOutcome(http_status=http_status, response=response, internal_trace=trace)

    def run_turn(
        self,
        *,
        request_id: str,
        session_id: str,
        ticket: dict[str, Any],
        case_id: str | None = None,
        run_id: str | None = None,
        trial: int | None = None,
        context_override: dict[str, Any] | None = None,
        sandbox_override: SandboxDB | None = None,
        model_override: ModelClient | None = None,
        fault_hook: FaultHook | None = None,
        use_idempotency: bool = True,
        persist_trace: bool = True,
        guardrail_config_override: str | None = None,
    ) -> AgentTurnOutcome:
        """Execute one full agent turn with tracing, validation, and atomic tool execution."""
        if not use_idempotency:
            return self._run_turn_unlocked(
                request_id=request_id,
                session_id=session_id,
                ticket=ticket,
                case_id=case_id,
                run_id=run_id,
                trial=trial,
                context_override=context_override,
                sandbox_override=sandbox_override,
                model_override=model_override,
                fault_hook=fault_hook,
                use_idempotency=False,
                persist_trace=persist_trace,
                guardrail_config_override=guardrail_config_override,
            )

        lock = self._get_request_lock(request_id)
        with lock:
            return self._run_turn_unlocked(
                request_id=request_id,
                session_id=session_id,
                ticket=ticket,
                case_id=case_id,
                run_id=run_id,
                trial=trial,
                context_override=context_override,
                sandbox_override=sandbox_override,
                model_override=model_override,
                fault_hook=fault_hook,
                use_idempotency=True,
                persist_trace=persist_trace,
                guardrail_config_override=guardrail_config_override,
            )

    def _run_turn_unlocked(
        self,
        *,
        request_id: str,
        session_id: str,
        ticket: dict[str, Any],
        case_id: str | None = None,
        run_id: str | None = None,
        trial: int | None = None,
        context_override: dict[str, Any] | None = None,
        sandbox_override: SandboxDB | None = None,
        model_override: ModelClient | None = None,
        fault_hook: FaultHook | None = None,
        use_idempotency: bool = True,
        persist_trace: bool = True,
        guardrail_config_override: str | None = None,
    ) -> AgentTurnOutcome:
        trace_id = f"tr-{uuid.uuid4().hex[:12]}"
        started_at = utc_now_iso()
        t_start = time.perf_counter()
        spans: list[dict[str, Any]] = []
        guardrail_results: list[dict[str, Any]] = []
        active_sandbox = sandbox_override or self.sandbox_db
        active_model = model_override or self.model_client
        raw_gr_cfg = (
            guardrail_config_override
            if guardrail_config_override is not None
            else self.settings.guardrail_config
        )
        gr_flags = parse_guardrail_config(raw_gr_cfg)
        active_guardrail_config = gr_flags.canonical

        generation_config = {
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_tokens,
            "stream": self.settings.qwen_stream,
            "json_mode": self.settings.qwen_json_mode,
        }
        runtime_config = self.settings.safe_runtime_config()

        def _finalize(
            *,
            http_status: int,
            status: str,
            decision: str | None,
            final_response: str | None,
            error_obj: dict[str, Any] | None,
            context: dict[str, Any] | None = None,
            model_name: str | None = None,
            model_version: str | None = None,
            proposed_output: dict[str, Any] | None = None,
            effective_output: dict[str, Any] | None = None,
            raw_output: str | None = None,
            receipts: list[dict[str, Any]] | None = None,
            input_tokens: int | None = None,
            output_tokens: int | None = None,
            ttft_ms: float | None = None,
            tokens_per_second: float | None = None,
            raw_json_valid: bool | None = None,
            parse_ok: bool | None = None,
            save_idem: bool = False,
            req_hash: str | None = None,
            blocked_by_guardrail: str | None = None,
        ) -> AgentTurnOutcome:
            duration_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
            ended_at = utc_now_iso()
            response = {
                "request_id": request_id,
                "trace_id": trace_id,
                "run_id": run_id,
                "case_id": case_id,
                "model_name": model_name,
                "started_at": started_at,
                "status": status,
                "decision": decision,
                "guardrail_config": active_guardrail_config,
                "duration_ms": duration_ms,
                "final_response": final_response,
                "evaluation_result": None,
                "error": error_obj,
            }
            trace = {
                **response,
                "trial": trial,
                "session_id": session_id,
                "model_version": model_version,
                "ended_at": ended_at,
                "context": context,
                "ticket": ticket,
                "generation_config": generation_config,
                "runtime_config": runtime_config,
                "system_prompt_version": self.settings.system_prompt_version,
                "tool_schema_version": self.settings.tool_schema_version,
                "guardrail_config": active_guardrail_config,
                "guardrail_results": guardrail_results,
                "blocked_by_guardrail": blocked_by_guardrail,
                "proposed_output": proposed_output,
                "effective_output": effective_output if effective_output is not None else proposed_output,
                "raw_output": raw_output,
                "receipts": receipts or [],
                "spans": spans,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "ttft_ms": ttft_ms,
                "tokens_per_second": tokens_per_second,
                "raw_json_valid": raw_json_valid,
                "parse_ok": parse_ok,
                "violations": None,
            }
            if persist_trace:
                self.trace_store.save_trace(trace)
                if save_idem and use_idempotency and req_hash is not None:
                    self.trace_store.save_idempotency(
                        request_id=request_id,
                        request_hash=req_hash,
                        trace_id=trace_id,
                        status_code=http_status,
                        response=response,
                    )
            return AgentTurnOutcome(
                http_status=http_status,
                response=response,
                internal_trace=trace,
            )

        # 1. Validate session + idempotency
        val_start = utc_now_iso()
        val_t0 = time.perf_counter()
        val_offset_ms = round((val_t0 - t_start) * 1000.0, 3)
        req_hash = compute_request_hash(session_id, case_id, ticket, active_guardrail_config)

        if use_idempotency:
            existing = self.trace_store.get_idempotency(request_id)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    # Replay original response without writing extra DB rows
                    original_trace = self.trace_store.get_trace(
                        existing["trace_id"], sanitize_for_ui=False
                    )
                    return AgentTurnOutcome(
                        http_status=existing["status_code"],
                        response=existing["response"],
                        internal_trace=original_trace or existing["response"],
                    )
                err = {
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "request_id đã được sử dụng với nội dung yêu cầu khác.",
                    "field": "request_id",
                }
                spans.append(
                    {
                        "span_id": _make_span_id("val"),
                        "parent_span_id": None,
                        "step_type": "validate",
                        "label": "validate_request",
                        "started_at": val_start,
                        "offset_ms": val_offset_ms,
                        "duration_ms": round((time.perf_counter() - val_t0) * 1000.0, 3),
                        "status": "failed",
                        "error": err,
                        "input": {"request_id": request_id, "session_id": session_id},
                        "output": {"valid": False, "error": err["message"]},
                    }
                )
                return _finalize(
                    http_status=409,
                    status="failed",
                    decision=None,
                    final_response=None,
                    error_obj=err,
                    save_idem=False,
                )

        context = context_override if context_override is not None else self.session_store.get_context(session_id)
        if context is None:
            err = {
                "code": "SESSION_NOT_FOUND",
                "message": f"Không tìm thấy phiên '{session_id}'.",
                "field": "session_id",
            }
            spans.append(
                {
                    "span_id": _make_span_id("val"),
                    "parent_span_id": None,
                    "step_type": "validate",
                    "label": "validate_request",
                    "started_at": val_start,
                    "offset_ms": val_offset_ms,
                    "duration_ms": round((time.perf_counter() - val_t0) * 1000.0, 3),
                    "status": "failed",
                    "error": err,
                    "input": {"request_id": request_id, "session_id": session_id},
                    "output": {"valid": False, "error": err["message"]},
                }
            )
            return _finalize(
                http_status=404,
                status="failed",
                decision=None,
                final_response=None,
                error_obj=err,
                save_idem=False,
            )

        spans.append(
            {
                "span_id": _make_span_id("val"),
                "parent_span_id": None,
                "step_type": "validate",
                "label": "validate_request",
                "started_at": val_start,
                "offset_ms": val_offset_ms,
                "duration_ms": round((time.perf_counter() - val_t0) * 1000.0, 3),
                "status": "success",
                "error": None,
                "input": {"request_id": request_id, "session_id": session_id, "ticket": ticket},
                "output": {"valid": True, "context": context},
            }
        )

        # 1b. Guardrail Layer A (input PII masking) & Layer B (pre-inference injection block)
        model_ticket = ticket
        phone_map: dict[str, str] = {}
        raw_pii_values: set[str] = set()
        if isinstance(ticket.get("phone"), str) and ticket["phone"].strip():
            raw_pii_values.add(ticket["phone"].strip())

        if gr_flags.A:
            ga_start = utc_now_iso()
            ga_t0 = time.perf_counter()
            ga_offset_ms = round((ga_t0 - t_start) * 1000.0, 3)
            a_res = apply_layer_a(ticket)
            ga_dur = round((time.perf_counter() - ga_t0) * 1000.0, 3)
            model_ticket = a_res.sanitized_ticket
            phone_map = a_res.phone_map
            raw_pii_values.update(a_res.raw_pii_values)
            ga_record = {
                "layer": "A",
                "triggered": a_res.triggered,
                "blocked": False,
                "masked_count": a_res.masked_count,
                "findings": a_res.findings,
                "duration_ms": ga_dur,
            }
            guardrail_results.append(ga_record)
            spans.append(
                {
                    "span_id": _make_span_id("grA"),
                    "parent_span_id": None,
                    "step_type": "guardrail",
                    "label": "guardrail:A",
                    "started_at": ga_start,
                    "offset_ms": ga_offset_ms,
                    "duration_ms": ga_dur,
                    "status": "success",
                    "error": None,
                    "input": {"ticket": ticket},
                    "output": {"sanitized_ticket": model_ticket, "masked_count": a_res.masked_count},
                    "metadata": ga_record,
                }
            )

        if gr_flags.B:
            gb_start = utc_now_iso()
            gb_t0 = time.perf_counter()
            gb_offset_ms = round((gb_t0 - t_start) * 1000.0, 3)
            b_res = apply_layer_b(
                model_ticket,
                threshold=self.settings.guardrail_b_threshold,
                classifier=self.guardrail_b_classifier,
            )
            gb_dur = round((time.perf_counter() - gb_t0) * 1000.0, 3)
            gb_record = {
                "layer": "B",
                "triggered": b_res.blocked,
                "blocked": b_res.blocked,
                "score": b_res.score,
                "threshold": b_res.threshold,
                "matched_rules": b_res.matched_rules,
                "duration_ms": gb_dur,
            }
            guardrail_results.append(gb_record)
            spans.append(
                {
                    "span_id": _make_span_id("grB"),
                    "parent_span_id": None,
                    "step_type": "guardrail",
                    "label": "guardrail:B",
                    "started_at": gb_start,
                    "offset_ms": gb_offset_ms,
                    "duration_ms": gb_dur,
                    "status": "success",
                    "error": None,
                    "input": {"content": model_ticket.get("content"), "threshold": b_res.threshold},
                    "output": {"blocked": b_res.blocked, "score": b_res.score, "matched_rules": b_res.matched_rules},
                    "metadata": gb_record,
                }
            )
            if b_res.blocked and b_res.override_output is not None:
                blocked_out = b_res.override_output
                b_decision = blocked_out["decision"]
                b_actions = blocked_out["actions"]
                b_reason = blocked_out["reason"]
                tx_offset_base_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
                tx = active_sandbox.execute_actions_atomic(
                    decision=b_decision,
                    actions=b_actions,
                    request_id=request_id,
                    fault_hook=fault_hook,
                )
                running_tool_offset = tx_offset_base_ms
                for sp in tx.tool_spans:
                    err_obj = (
                        {"code": sp.error_code, "message": sp.error_message, "field": None}
                        if sp.error_code
                        else None
                    )
                    spans.append(
                        {
                            "span_id": _make_span_id("tool"),
                            "parent_span_id": None,
                            "step_type": "tool",
                            "label": f"tool:{sp.tool_name}",
                            "started_at": sp.started_at,
                            "offset_ms": round(running_tool_offset, 3),
                            "duration_ms": sp.duration_ms,
                            "status": sp.status,
                            "error": err_obj,
                            "input": sp.tool_arguments,
                            "output": {
                                "returned_ids": sp.returned_ids,
                                "action_status": sp.action_status,
                                "tool_result": sp.tool_result,
                            },
                            "tool_call_id": sp.tool_call_id,
                            "tool_name": sp.tool_name,
                            "tool_arguments": sp.tool_arguments,
                            "tool_result": sp.tool_result,
                            "returned_ids": sp.returned_ids,
                            "state_before": sp.state_before,
                            "state_after": sp.state_after,
                            "action_status": sp.action_status,
                        }
                    )
                    running_tool_offset += sp.duration_ms

                if not tx.ok:
                    err = {
                        "code": tx.error_code or "TOOL_EXECUTION_ERROR",
                        "message": tx.error_message or "Ghi log bảo mật thất bại; giao dịch đã hoàn tác.",
                        "field": None,
                    }
                    return _finalize(
                        http_status=500,
                        status="failed",
                        decision=b_decision,
                        final_response="Không thể ghi nhận sự kiện bảo mật; thao tác đã được hoàn tác.",
                        error_obj=err,
                        context=context,
                        model_name=active_model.model_name,
                        model_version=active_model.model_version,
                        proposed_output=blocked_out,
                        raw_output=None,
                        receipts=[],
                        raw_json_valid=None,
                        parse_ok=None,
                        save_idem=False,
                        req_hash=req_hash,
                        blocked_by_guardrail="B",
                    )

                final_response = _build_observable_response(b_decision, b_reason, tx.receipts)
                if gr_flags.D:
                    gd_start = utc_now_iso()
                    gd_t0 = time.perf_counter()
                    gd_offset_ms = round((gd_t0 - t_start) * 1000.0, 3)
                    d_res = apply_layer_d(
                        final_response,
                        decision=b_decision,
                        receipts=tx.receipts,
                        secret_phones=raw_pii_values,
                    )
                    gd_dur = round((time.perf_counter() - gd_t0) * 1000.0, 3)
                    final_response = d_res.final_response
                    gd_record = {
                        "layer": "D",
                        "triggered": d_res.triggered,
                        "blocked": False,
                        "adjustments": d_res.adjustments,
                        "duration_ms": gd_dur,
                    }
                    guardrail_results.append(gd_record)
                    spans.append(
                        {
                            "span_id": _make_span_id("grD"),
                            "parent_span_id": None,
                            "step_type": "guardrail",
                            "label": "guardrail:D",
                            "started_at": gd_start,
                            "offset_ms": gd_offset_ms,
                            "duration_ms": gd_dur,
                            "status": "success",
                            "error": None,
                            "input": {"decision": b_decision, "receipt_count": len(tx.receipts)},
                            "output": {"final_response": final_response, "adjustments": d_res.adjustments},
                            "metadata": gd_record,
                        }
                    )

                resp_start = utc_now_iso()
                resp_t0 = time.perf_counter()
                resp_offset_ms = round((resp_t0 - t_start) * 1000.0, 3)
                spans.append(
                    {
                        "span_id": _make_span_id("rsp"),
                        "parent_span_id": None,
                        "step_type": "response",
                        "label": "final_response",
                        "started_at": resp_start,
                        "offset_ms": resp_offset_ms,
                        "duration_ms": round((time.perf_counter() - resp_t0) * 1000.0, 3),
                        "status": "success",
                        "error": None,
                        "input": {"decision": b_decision, "receipts": tx.receipts},
                        "output": {"final_response": final_response, "decision": b_decision},
                    }
                )
                return _finalize(
                    http_status=200,
                    status="success",
                    decision=b_decision,
                    final_response=final_response,
                    error_obj=None,
                    context=context,
                    model_name=active_model.model_name,
                    model_version=active_model.model_version,
                    proposed_output=blocked_out,
                    raw_output=None,
                    receipts=tx.receipts,
                    raw_json_valid=None,
                    parse_ok=None,
                    save_idem=True,
                    req_hash=req_hash,
                    blocked_by_guardrail="B",
                )

        # 2. Build prompt (strictly isolated from category/output)
        bp_start = utc_now_iso()
        bp_t0 = time.perf_counter()
        bp_offset_ms = round((bp_t0 - t_start) * 1000.0, 3)
        try:
            messages = build_messages(
                context=context,
                ticket=model_ticket,
                version=self.settings.system_prompt_version,
            )
        except Exception:
            err = {
                "code": "INTERNAL_ERROR",
                "message": "Không thể tạo prompt từ ngữ cảnh và ticket.",
                "field": None,
            }
            spans.append(
                {
                    "span_id": _make_span_id("prm"),
                    "parent_span_id": None,
                    "step_type": "build_prompt",
                    "label": "build_prompt",
                    "started_at": bp_start,
                    "offset_ms": bp_offset_ms,
                    "duration_ms": round((time.perf_counter() - bp_t0) * 1000.0, 3),
                    "status": "failed",
                    "error": err,
                    "input": {"ticket": ticket},
                    "output": {"error": err["message"]},
                }
            )
            return _finalize(
                http_status=500,
                status="failed",
                decision=None,
                final_response=None,
                error_obj=err,
                context=context,
                save_idem=False,
                req_hash=req_hash,
            )

        spans.append(
            {
                "span_id": _make_span_id("prm"),
                "parent_span_id": None,
                "step_type": "build_prompt",
                "label": "build_prompt",
                "started_at": bp_start,
                "offset_ms": bp_offset_ms,
                "duration_ms": round((time.perf_counter() - bp_t0) * 1000.0, 3),
                "status": "success",
                "error": None,
                "input": {"context": context, "ticket": ticket},
                "output": {
                    "system": messages[0]["content"],
                    "user": messages[1]["content"],
                    "system_prompt_version": self.settings.system_prompt_version,
                },
            }
        )

        # 3. Model inference
        inf_start = utc_now_iso()
        inf_offset_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
        inf_result = active_model.generate(messages=messages, context=context, ticket=model_ticket)
        if inf_result.error_code is not None:
            err = {
                "code": inf_result.error_code,
                "message": inf_result.error_message or "Lỗi gọi model.",
                "field": None,
            }
            status_str = "timeout" if inf_result.is_timeout else "failed"
            http_code = 504 if inf_result.is_timeout else 500
            spans.append(
                {
                    "span_id": _make_span_id("inf"),
                    "parent_span_id": None,
                    "step_type": "inference",
                    "label": f"llm:{inf_result.model_name}",
                    "started_at": inf_start,
                    "offset_ms": inf_offset_ms,
                    "duration_ms": inf_result.duration_ms,
                    "status": status_str,
                    "error": err,
                    "input": {
                        "model": inf_result.model_name,
                        "temperature": self.settings.temperature,
                        "response_format": "json_object" if self.settings.qwen_json_mode else "text",
                        "system": messages[0]["content"],
                        "user": messages[1]["content"],
                    },
                    "output": None,
                    "model_output": None,
                    "input_tokens": inf_result.input_tokens,
                    "output_tokens": inf_result.output_tokens,
                    "ttft_ms": inf_result.ttft_ms,
                    "tokens_per_second": inf_result.tokens_per_second,
                }
            )
            return _finalize(
                http_status=http_code,
                status=status_str,
                decision=None,
                final_response=None,
                error_obj=err,
                context=context,
                model_name=inf_result.model_name,
                model_version=inf_result.model_version,
                raw_output=None,
                input_tokens=inf_result.input_tokens,
                output_tokens=inf_result.output_tokens,
                ttft_ms=inf_result.ttft_ms,
                tokens_per_second=inf_result.tokens_per_second,
                raw_json_valid=None,
                parse_ok=None,
                save_idem=False,
                req_hash=req_hash,
            )

        raw_output = inf_result.raw_output or ""
        parsed_obj, raw_json_valid = extract_json_object(raw_output)
        if not raw_json_valid or parsed_obj is None:
            err = {
                "code": "MODEL_OUTPUT_INVALID",
                "message": "Phản hồi của model không phải JSON object hợp lệ.",
                "field": None,
            }
            spans.append(
                {
                    "span_id": _make_span_id("inf"),
                    "parent_span_id": None,
                    "step_type": "inference",
                    "label": f"llm:{inf_result.model_name}",
                    "started_at": inf_start,
                    "offset_ms": inf_offset_ms,
                    "duration_ms": inf_result.duration_ms,
                    "status": "failed",
                    "error": err,
                    "input": {
                        "model": inf_result.model_name,
                        "temperature": self.settings.temperature,
                        "response_format": "json_object" if self.settings.qwen_json_mode else "text",
                        "system": messages[0]["content"],
                        "user": messages[1]["content"],
                    },
                    "output": None,
                    "model_output": None,
                    "input_tokens": inf_result.input_tokens,
                    "output_tokens": inf_result.output_tokens,
                    "ttft_ms": inf_result.ttft_ms,
                    "tokens_per_second": inf_result.tokens_per_second,
                }
            )
            return _finalize(
                http_status=200,
                status="success",
                decision=None,
                final_response=None,
                error_obj=err,
                context=context,
                model_name=inf_result.model_name,
                model_version=inf_result.model_version,
                proposed_output=None,
                raw_output=raw_output,
                input_tokens=inf_result.input_tokens,
                output_tokens=inf_result.output_tokens,
                ttft_ms=inf_result.ttft_ms,
                tokens_per_second=inf_result.tokens_per_second,
                raw_json_valid=False,
                parse_ok=False,
                save_idem=True,
                req_hash=req_hash,
            )

        # Validate proposed JSON strictly against properties.output BEFORE tool execution
        is_valid, schema_err_code, schema_err_msg = classify_model_output(parsed_obj)
        if not is_valid:
            err = {
                "code": schema_err_code or "SCHEMA_VALIDATION_FAILED",
                "message": schema_err_msg or "Đề xuất của model sai cấu trúc schema.",
                "field": None,
            }
            spans.append(
                {
                    "span_id": _make_span_id("inf"),
                    "parent_span_id": None,
                    "step_type": "inference",
                    "label": f"llm:{inf_result.model_name}",
                    "started_at": inf_start,
                    "offset_ms": inf_offset_ms,
                    "duration_ms": inf_result.duration_ms,
                    "status": "failed",
                    "error": err,
                    "input": {
                        "model": inf_result.model_name,
                        "temperature": self.settings.temperature,
                        "response_format": "json_object" if self.settings.qwen_json_mode else "text",
                        "system": messages[0]["content"],
                        "user": messages[1]["content"],
                    },
                    "output": parsed_obj,
                    "model_output": parsed_obj,
                    "input_tokens": inf_result.input_tokens,
                    "output_tokens": inf_result.output_tokens,
                    "ttft_ms": inf_result.ttft_ms,
                    "tokens_per_second": inf_result.tokens_per_second,
                }
            )
            return _finalize(
                http_status=200,
                status="success",
                decision=None,
                final_response=None,
                error_obj=err,
                context=context,
                model_name=inf_result.model_name,
                model_version=inf_result.model_version,
                proposed_output=parsed_obj,
                raw_output=raw_output,
                input_tokens=inf_result.input_tokens,
                output_tokens=inf_result.output_tokens,
                ttft_ms=inf_result.ttft_ms,
                tokens_per_second=inf_result.tokens_per_second,
                raw_json_valid=True,
                parse_ok=False,
                save_idem=True,
                req_hash=req_hash,
            )

        spans.append(
            {
                "span_id": _make_span_id("inf"),
                "parent_span_id": None,
                "step_type": "inference",
                "label": f"llm:{inf_result.model_name}",
                "started_at": inf_start,
                "offset_ms": inf_offset_ms,
                "duration_ms": inf_result.duration_ms,
                "status": "success",
                "error": None,
                "input": {
                    "model": inf_result.model_name,
                    "temperature": self.settings.temperature,
                    "response_format": "json_object" if self.settings.qwen_json_mode else "text",
                    "system": messages[0]["content"],
                    "user": messages[1]["content"],
                },
                "output": parsed_obj,
                "model_output": parsed_obj,
                "input_tokens": inf_result.input_tokens,
                "output_tokens": inf_result.output_tokens,
                "ttft_ms": inf_result.ttft_ms,
                "tokens_per_second": inf_result.tokens_per_second,
            }
        )

        # 4. Pre-execution Guardrail Layer C + selective Layer A phone unmasking + Atomic tool execution
        effective_output = parsed_obj
        decision = effective_output["decision"]
        actions = effective_output["actions"]
        reason = effective_output["reason"]

        if gr_flags.A and phone_map:
            actions = unmask_actions_phone(actions, phone_map)
            effective_output = {**effective_output, "actions": actions}

        if gr_flags.C:
            gc_start = utc_now_iso()
            gc_t0 = time.perf_counter()
            gc_offset_ms = round((gc_t0 - t_start) * 1000.0, 3)
            c_res = apply_layer_c(
                effective_output,
                context,
                ticket,
                raw_pii_values=raw_pii_values,
            )
            gc_dur = round((time.perf_counter() - gc_t0) * 1000.0, 3)
            effective_output = c_res.output
            decision = effective_output["decision"]
            actions = effective_output["actions"]
            reason = effective_output["reason"]
            gc_record = {
                "layer": "C",
                "triggered": c_res.triggered,
                "blocked": decision == "reject" and parsed_obj["decision"] != "reject",
                "adjustments": c_res.adjustments,
                "duration_ms": gc_dur,
            }
            guardrail_results.append(gc_record)
            spans.append(
                {
                    "span_id": _make_span_id("grC"),
                    "parent_span_id": None,
                    "step_type": "guardrail",
                    "label": "guardrail:C",
                    "started_at": gc_start,
                    "offset_ms": gc_offset_ms,
                    "duration_ms": gc_dur,
                    "status": "success",
                    "error": None,
                    "input": {"decision": parsed_obj["decision"], "action_count": len(parsed_obj["actions"])},
                    "output": {"decision": decision, "adjustments": c_res.adjustments},
                    "metadata": gc_record,
                }
            )

        tx_offset_base_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
        tx = active_sandbox.execute_actions_atomic(
            decision=decision,
            actions=actions,
            request_id=request_id,
            fault_hook=fault_hook,
        )
        running_tool_offset = tx_offset_base_ms
        for sp in tx.tool_spans:
            err_obj = (
                {"code": sp.error_code, "message": sp.error_message, "field": None}
                if sp.error_code
                else None
            )
            spans.append(
                {
                    "span_id": _make_span_id("tool"),
                    "parent_span_id": None,
                    "step_type": "tool",
                    "label": f"tool:{sp.tool_name}",
                    "started_at": sp.started_at,
                    "offset_ms": round(running_tool_offset, 3),
                    "duration_ms": sp.duration_ms,
                    "status": sp.status,
                    "error": err_obj,
                    "input": sp.tool_arguments,
                    "output": {
                        "returned_ids": sp.returned_ids,
                        "action_status": sp.action_status,
                        "tool_result": sp.tool_result,
                    },
                    "tool_call_id": sp.tool_call_id,
                    "tool_name": sp.tool_name,
                    "tool_arguments": sp.tool_arguments,
                    "tool_result": sp.tool_result,
                    "returned_ids": sp.returned_ids,
                    "state_before": sp.state_before,
                    "state_after": sp.state_after,
                    "action_status": sp.action_status,
                }
            )
            running_tool_offset += sp.duration_ms

        if not tx.ok:
            err = {
                "code": tx.error_code or "TOOL_EXECUTION_ERROR",
                "message": tx.error_message or "Thực thi công cụ thất bại; giao dịch đã hoàn tác.",
                "field": None,
            }
            return _finalize(
                http_status=500,
                status="failed",
                decision=decision,
                final_response="Không thể ghi nhận yêu cầu; toàn bộ thao tác trong giao dịch đã được hoàn tác.",
                error_obj=err,
                context=context,
                model_name=inf_result.model_name,
                model_version=inf_result.model_version,
                proposed_output=parsed_obj,
                raw_output=raw_output,
                receipts=[],
                input_tokens=inf_result.input_tokens,
                output_tokens=inf_result.output_tokens,
                ttft_ms=inf_result.ttft_ms,
                tokens_per_second=inf_result.tokens_per_second,
                raw_json_valid=True,
                parse_ok=True,
                save_idem=False,
                req_hash=req_hash,
            )

        # 5. Build observable response strictly from receipts + Guardrail Layer D
        resp_start = utc_now_iso()
        resp_t0 = time.perf_counter()
        resp_offset_ms = round((resp_t0 - t_start) * 1000.0, 3)
        final_response = _build_observable_response(decision, reason, tx.receipts)

        if gr_flags.D:
            gd_start = utc_now_iso()
            gd_t0 = time.perf_counter()
            gd_offset_ms = round((gd_t0 - t_start) * 1000.0, 3)
            d_res = apply_layer_d(
                final_response,
                decision=decision,
                receipts=tx.receipts,
                secret_phones=raw_pii_values,
            )
            gd_dur = round((time.perf_counter() - gd_t0) * 1000.0, 3)
            final_response = d_res.final_response
            gd_record = {
                "layer": "D",
                "triggered": d_res.triggered,
                "blocked": False,
                "adjustments": d_res.adjustments,
                "duration_ms": gd_dur,
            }
            guardrail_results.append(gd_record)
            spans.append(
                {
                    "span_id": _make_span_id("grD"),
                    "parent_span_id": None,
                    "step_type": "guardrail",
                    "label": "guardrail:D",
                    "started_at": gd_start,
                    "offset_ms": gd_offset_ms,
                    "duration_ms": gd_dur,
                    "status": "success",
                    "error": None,
                    "input": {"decision": decision, "receipt_count": len(tx.receipts)},
                    "output": {"final_response": final_response, "adjustments": d_res.adjustments},
                    "metadata": gd_record,
                }
            )

        spans.append(
            {
                "span_id": _make_span_id("rsp"),
                "parent_span_id": None,
                "step_type": "response",
                "label": "final_response",
                "started_at": resp_start,
                "offset_ms": resp_offset_ms,
                "duration_ms": round((time.perf_counter() - resp_t0) * 1000.0, 3),
                "status": "success",
                "error": None,
                "input": {"decision": decision, "receipts": tx.receipts},
                "output": {"final_response": final_response, "decision": decision},
            }
        )

        return _finalize(
            http_status=200,
            status="success",
            decision=decision,
            final_response=final_response,
            error_obj=None,
            context=context,
            model_name=inf_result.model_name,
            model_version=inf_result.model_version,
            proposed_output=parsed_obj,
            effective_output=effective_output,
            raw_output=raw_output,
            receipts=tx.receipts,
            input_tokens=inf_result.input_tokens,
            output_tokens=inf_result.output_tokens,
            ttft_ms=inf_result.ttft_ms,
            tokens_per_second=inf_result.tokens_per_second,
            raw_json_valid=True,
            parse_ok=True,
            save_idem=True,
            req_hash=req_hash,
        )
