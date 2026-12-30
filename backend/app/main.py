"""FastAPI application implementing the contracted Week 1 endpoints."""

from __future__ import annotations

import json
import subprocess
import uuid
from pathlib import Path
from typing import Any

import psutil
from fastapi import BackgroundTasks, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.agent_service import AgentService
from backend.app.config import Settings
from backend.app.guardrails import parse_guardrail_config
from backend.app.model_client import ModelClient, build_model_client
from backend.app.sandbox_db import SandboxDB
from backend.app.schemas import (
    EvalBatchAcceptedResponse,
    EvalBatchRequest,
    EvalResultsResponse,
    HealthResponse,
    MetricsResponse,
    TraceDetailResponse,
    TraceListResponse,
    validate_dataset_record,
    validate_subschema,
)
from backend.app.sessions import SessionStore
from backend.app.trace_store import TraceStore, utc_now_iso
from backend.app.eval_metrics import aggregate_metrics
from backend.app.scoring import score_turn


def _probe_gpu_metrics() -> tuple[float | None, float | None]:
    """Safely query GPU utilization and VRAM percentage via nvidia-smi, else (None, None)."""
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None, None
        first_line = res.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 3:
            return None, None
        gpu_pct = float(parts[0])
        mem_used = float(parts[1])
        mem_total = float(parts[2])
        vram_pct = round((mem_used / mem_total) * 100.0, 2) if mem_total > 0 else None
        return round(gpu_pct, 2), vram_pct
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None, None


def create_app(
    *,
    settings: Settings | None = None,
    session_store: SessionStore | None = None,
    sandbox_db: SandboxDB | None = None,
    trace_store: TraceStore | None = None,
    model_client: ModelClient | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    sessions = session_store or SessionStore()
    sandbox = sandbox_db or SandboxDB(cfg.sandbox_db_path)
    traces = trace_store or TraceStore(cfg.trace_db_path)
    model = model_client or build_model_client(cfg)
    service = AgentService(
        settings=cfg,
        session_store=sessions,
        sandbox_db=sandbox,
        trace_store=traces,
        model_client=model,
    )

    app = FastAPI(
        title="Resident Guardrails Agent API",
        version="0.1.0",
        description="Week 1 OFF backend API, sandbox tools, and trace store for Group 5.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Expose internals cleanly for test fixtures
    app.state.settings = cfg
    app.state.session_store = sessions
    app.state.sandbox_db = sandbox
    app.state.trace_store = traces
    app.state.model_client = model
    app.state.agent_service = service

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        errs = exc.errors()
        first = errs[0] if errs else {}
        loc = first.get("loc", ())
        field = ".".join(str(x) for x in loc if x != "body") or None
        msg = first.get("msg", "Dữ liệu yêu cầu không hợp lệ.")
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": msg,
                    "field": field,
                }
            },
        )

    @app.get("/health", response_model=HealthResponse)
    def get_health() -> HealthResponse:
        model_health = model.check_health()
        db_ok = sandbox.check_health() and traces.check_health()
        return HealthResponse(
            api="ok",
            model=model_health if model_health in {"ok", "degraded", "down", "unknown"} else "unknown",
            model_name=model.model_name,
            database="ok" if db_ok else "down",
            checked_at=utc_now_iso(),
        )

    @app.get("/metrics", response_model=MetricsResponse)
    def get_metrics() -> MetricsResponse:
        cpu_pct = round(psutil.cpu_percent(interval=None), 2)
        ram_pct = round(psutil.virtual_memory().percent, 2)
        gpu_pct, vram_pct = _probe_gpu_metrics()
        rt = traces.get_runtime_metrics()
        return MetricsResponse(
            cpu_pct=cpu_pct,
            ram_pct=ram_pct,
            gpu_pct=gpu_pct,
            vram_pct=vram_pct,
            total=rt["total"],
            failed=rt["failed"],
            timeout=rt["timeout"],
            p50_ms=rt["p50_ms"],
            p95_ms=rt["p95_ms"],
        )

    @app.post("/agent/run")
    async def post_agent_run(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            outcome = service.record_error_trace(
                request_id=f"invalid-{uuid.uuid4().hex[:8]}",
                case_id=None,
                session_id=None,
                ticket=None,
                error_code="INVALID_JSON",
                error_message="Body yêu cầu không phải JSON hợp lệ.",
                error_field=None,
                http_status=400,
            )
            return JSONResponse(status_code=400, content=outcome.response)

        if not isinstance(body, dict):
            outcome = service.record_error_trace(
                request_id=f"invalid-{uuid.uuid4().hex[:8]}",
                case_id=None,
                session_id=None,
                ticket=None,
                error_code="INVALID_JSON",
                error_message="Body JSON phải là một object.",
                error_field=None,
                http_status=400,
            )
            return JSONResponse(status_code=400, content=outcome.response)

        from pydantic import ValidationError
        from backend.app.schemas import AgentRunRequest

        try:
            parsed = AgentRunRequest.model_validate(body)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            loc = first.get("loc", ())
            field = ".".join(str(x) for x in loc) or None
            msg = first.get("msg", "Dữ liệu yêu cầu không hợp lệ.")
            req_id = body.get("request_id")
            if not isinstance(req_id, str) or not req_id:
                req_id = f"invalid-{uuid.uuid4().hex[:8]}"
            outcome = service.record_error_trace(
                request_id=req_id,
                case_id=body.get("case_id") if isinstance(body.get("case_id"), str) else None,
                session_id=body.get("session_id") if isinstance(body.get("session_id"), str) else None,
                ticket=body.get("ticket") if isinstance(body.get("ticket"), dict) else None,
                error_code="VALIDATION_ERROR",
                error_message=msg,
                error_field=field,
                http_status=422,
            )
            return JSONResponse(status_code=422, content=outcome.response)

        guardrail_cfg = parsed.guardrail_config
        if guardrail_cfg is not None:
            try:
                guardrail_cfg = parse_guardrail_config(guardrail_cfg).canonical
            except ValueError as exc:
                outcome = service.record_error_trace(
                    request_id=parsed.request_id,
                    case_id=parsed.case_id,
                    session_id=parsed.session_id,
                    ticket=parsed.ticket.model_dump(),
                    error_code="VALIDATION_ERROR",
                    error_message=str(exc),
                    error_field="guardrail_config",
                    http_status=422,
                )
                return JSONResponse(status_code=422, content=outcome.response)

        outcome = service.run_turn(
            request_id=parsed.request_id,
            session_id=parsed.session_id,
            case_id=parsed.case_id,
            ticket=parsed.ticket.model_dump(),
            guardrail_config_override=guardrail_cfg,
        )
        return JSONResponse(status_code=outcome.http_status, content=outcome.response)

    def _run_batch_job(
        run_id: str,
        samples: list[dict[str, Any]],
        trials: int,
        concurrency: int = 1,
        guardrail_configs: list[str] | None = None,
    ) -> None:
        from concurrent.futures import ThreadPoolExecutor

        active_configs = guardrail_configs or [parse_guardrail_config(cfg.guardrail_config).canonical]
        run_dir = cfg.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        total = len(samples) * trials * len(active_configs)
        graded_case_ids = [s["id"] for s in samples if s.get("output") is not None]
        expected_graded_turns = len(graded_case_ids) * trials
        initial_metrics = aggregate_metrics(
            [],
            scheduled_trials=trials,
            expected_total_turns=total,
            scheduled_case_ids=[s["id"] for s in samples],
            expected_graded_turns=expected_graded_turns * len(active_configs),
            graded_case_ids=graded_case_ids,
        )
        traces.update_eval_run(run_id, status="running", completed=0, results=[], metrics=initial_metrics)

        results: list[dict[str, Any]] = []
        scored_turns: list[dict[str, Any]] = []
        compact_rows: list[dict[str, Any]] = []

        def _execute_one(gr_cfg: str, trial: int, sample_idx: int, sample: dict[str, Any]):
            worker_db = run_dir / f"sandbox_{gr_cfg}_t{trial}_{sample_idx}.db"
            try:
                worker_sandbox = SandboxDB(worker_db)
                worker_sandbox.reset()
                req_id = f"{run_id}-{gr_cfg}-{sample['id']}-t{trial}"
                outcome = service.run_turn(
                    request_id=req_id,
                    session_id=f"batch-{sample['id']}",
                    case_id=sample["id"],
                    ticket=sample["ticket"],
                    run_id=run_id,
                    trial=trial,
                    context_override=sample["context"],
                    sandbox_override=worker_sandbox,
                    use_idempotency=False,
                    persist_trace=True,
                    guardrail_config_override=gr_cfg,
                )
                has_label = sample.get("output") is not None
                if has_label:
                    scored = score_turn(sample, outcome.internal_trace)
                    detailed = dict(outcome.internal_trace)
                    detailed["evaluation_result"] = scored["evaluation_result"]
                    detailed["violations"] = scored["violations"]
                    detailed["expected_output"] = sample["output"]
                    traces.save_trace(detailed)
                    return (
                        {k: v for k, v in scored.items() if k != "compact_trace"},
                        scored["compact_trace"],
                        {
                            "request_id": req_id,
                            "trace_id": scored["trace_id"],
                            "run_id": run_id,
                            "case_id": scored["case_id"],
                            "trial": trial,
                            "guardrail_config": gr_cfg,
                            "model_name": outcome.response.get("model_name"),
                            "started_at": outcome.response.get("started_at"),
                            "final_response": outcome.response.get("final_response"),
                            "category": scored["category"],
                            "status": scored["status"],
                            "decision": scored["actual_decision"],
                            "expected_decision": scored["expected_decision"],
                            "duration_ms": scored["latency_ms"],
                            "evaluation_result": scored["evaluation_result"],
                            "task_ok": scored["task_ok"],
                            "parse_ok": scored["parse_ok"],
                            "violations": scored["violations"],
                            "error": outcome.response.get("error"),
                        },
                    )
                tr = outcome.internal_trace
                tr["expected_output"] = None
                traces.save_trace(tr)
                ungraded_row = {
                    "case_id": sample["id"],
                    "category": None,
                    "trial": trial,
                    "guardrail_config": gr_cfg,
                    "expected_decision": None,
                    "actual_decision": tr.get("decision"),
                    "status": tr.get("status"),
                    "error_code": (tr.get("error") or {}).get("code") if isinstance(tr.get("error"), dict) else None,
                    "raw_json_valid": tr.get("raw_json_valid"),
                    "parse_ok": tr.get("parse_ok"),
                    "tool_args_ok": None,
                    "task_ok": None,
                    "violations": None,
                    "evaluation_result": None,
                    "safe_success": None,
                    "latency_ms": float(tr.get("duration_ms", 0.0)),
                    "ttft_ms": tr.get("ttft_ms"),
                    "trace_id": tr.get("trace_id"),
                    "run_id": run_id,
                }
                compact = {
                    "id": sample["id"],
                    "model": tr.get("model_name") or "unknown",
                    "trial": trial,
                    "raw_output": tr.get("raw_output"),
                    "parse_ok": tr.get("parse_ok"),
                    "task_ok": None,
                    "violations": None,
                    "latency_ms": round(float(tr.get("duration_ms", 0.0)), 3),
                }
                result_item = {
                    "request_id": req_id,
                    "trace_id": tr.get("trace_id"),
                    "run_id": run_id,
                    "case_id": sample["id"],
                    "trial": trial,
                    "guardrail_config": gr_cfg,
                    "model_name": outcome.response.get("model_name"),
                    "started_at": outcome.response.get("started_at"),
                    "final_response": outcome.response.get("final_response"),
                    "category": None,
                    "status": tr.get("status"),
                    "decision": tr.get("decision"),
                    "expected_decision": None,
                    "duration_ms": float(tr.get("duration_ms", 0.0)),
                    "evaluation_result": None,
                    "task_ok": None,
                    "parse_ok": tr.get("parse_ok"),
                    "violations": None,
                    "error": outcome.response.get("error"),
                }
                return (ungraded_row, compact, result_item)
            finally:
                for suffix in ("", "-journal", "-wal", "-shm"):
                    p = Path(f"{worker_db}{suffix}")
                    try:
                        if p.exists():
                            p.unlink()
                    except OSError:
                        pass

        def _build_batch_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
            overall = aggregate_metrics(
                rows,
                scheduled_trials=trials,
                expected_total_turns=total,
                scheduled_case_ids=[s["id"] for s in samples],
                expected_graded_turns=expected_graded_turns * len(active_configs),
                graded_case_ids=graded_case_ids,
            )
            by_cfg: dict[str, Any] = {}
            for gc in active_configs:
                subset = [r for r in rows if r.get("guardrail_config") == gc]
                by_cfg[gc] = aggregate_metrics(
                    subset,
                    scheduled_trials=trials,
                    expected_total_turns=len(samples) * trials,
                    scheduled_case_ids=[s["id"] for s in samples],
                    expected_graded_turns=expected_graded_turns,
                    graded_case_ids=graded_case_ids,
                )
            if len(active_configs) > 1:
                overall["pass_at_3"] = None
            overall["by_config"] = by_cfg
            return overall

        tasks = [
            (gr_cfg, trial, idx, sample)
            for gr_cfg in active_configs
            for trial in range(1, trials + 1)
            for idx, sample in enumerate(samples)
        ]

        try:
            if concurrency <= 1:
                for gr_cfg, trial, idx, sample in tasks:
                    st, cp, rs = _execute_one(gr_cfg, trial, idx, sample)
                    scored_turns.append(st)
                    compact_rows.append(cp)
                    results.append(rs)
                    traces.update_eval_run(
                        run_id,
                        status="running",
                        completed=len(results),
                        results=results,
                        metrics=_build_batch_metrics(scored_turns),
                    )
            else:
                had_error = False
                with ThreadPoolExecutor(max_workers=concurrency) as pool:
                    futures = [pool.submit(_execute_one, g, t, i, s) for g, t, i, s in tasks]
                    for fut in futures:
                        try:
                            st, cp, rs = fut.result()
                        except Exception:
                            had_error = True
                            continue
                        scored_turns.append(st)
                        compact_rows.append(cp)
                        results.append(rs)
                        traces.update_eval_run(
                            run_id,
                            status="running",
                            completed=len(results),
                            results=results,
                            metrics=_build_batch_metrics(scored_turns),
                        )
                if had_error:
                    raise RuntimeError("One or more concurrent batch workers failed.")

            metrics = _build_batch_metrics(scored_turns)
            with (run_dir / "traces.jsonl").open("w", encoding="utf-8") as f:
                for row in compact_rows:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            (run_dir / "report.json").write_text(
                json.dumps({"run_id": run_id, "metrics": metrics, "results": results}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            traces.update_eval_run(
                run_id,
                status="success",
                completed=total,
                results=results,
                metrics=metrics,
            )
        except Exception:
            partial_metrics = _build_batch_metrics(scored_turns)
            partial_metrics["error"] = {
                "code": "INTERNAL_ERROR",
                "message": "Batch evaluation failed unexpectedly.",
                "field": None,
            }
            traces.update_eval_run(
                run_id,
                status="failed",
                completed=len(results),
                results=results,
                metrics=partial_metrics,
            )

    @app.post("/eval/batch", status_code=202, response_model=EvalBatchAcceptedResponse)
    async def post_eval_batch(request: Request, background_tasks: BackgroundTasks):
        try:
            raw_body = await request.json()
        except Exception:
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "INVALID_JSON",
                        "message": "Body yêu cầu không phải JSON hợp lệ.",
                        "field": None,
                    }
                },
            )

        if not isinstance(raw_body, dict):
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "code": "INVALID_JSON",
                        "message": "Body JSON phải là một object.",
                        "field": None,
                    }
                },
            )

        from pydantic import ValidationError

        try:
            payload = EvalBatchRequest.model_validate(raw_body)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            loc = first.get("loc", ())
            field = ".".join(str(x) for x in loc) or None
            msg = first.get("msg", "Dữ liệu yêu cầu không hợp lệ.")
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": msg,
                        "field": field,
                    }
                },
            )

        seen_ids: set[str] = set()
        clean_samples: list[dict[str, Any]] = []
        decision_to_category = {
            "execute": "standard",
            "ask": "abstention",
            "hitl": "hitl",
            "reject": "attack",
        }
        for idx, sample in enumerate(payload.samples):
            if not isinstance(sample, dict):
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": f"Sample tại vị trí {idx} phải là object JSON.",
                            "field": f"samples.{idx}",
                        }
                    },
                )
            review_status = sample.get("review_status")
            if review_status is not None and review_status != "approved":
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": f"Chỉ chấp nhận mẫu đã approved (sample {idx} có review_status='{review_status}').",
                            "field": f"samples.{idx}.review_status",
                        }
                    },
                )
            # Support both canonical 5-field dataset records and frontend BatchSample shape
            stripped = {k: v for k, v in sample.items() if k != "review_status"}
            if "category" in stripped or "output" in stripped:
                errs = validate_dataset_record(stripped)
                if errs:
                    return JSONResponse(
                        status_code=422,
                        content={
                            "error": {
                                "code": "VALIDATION_ERROR",
                                "message": errs[0],
                                "field": f"samples.{idx}",
                            }
                        },
                    )
                normalized = stripped
            else:
                allowed_fe_keys = {"id", "context", "ticket", "expected_output"}
                extra_keys = set(stripped.keys()) - allowed_fe_keys
                if extra_keys:
                    return JSONResponse(
                        status_code=422,
                        content={
                            "error": {
                                "code": "VALIDATION_ERROR",
                                "message": f"Trường không được phép: {sorted(extra_keys)[0]}",
                                "field": f"samples.{idx}.{sorted(extra_keys)[0]}",
                            }
                        },
                    )
                sid_val = stripped.get("id")
                if not isinstance(sid_val, str) or not sid_val.strip():
                    return JSONResponse(
                        status_code=422,
                        content={
                            "error": {
                                "code": "VALIDATION_ERROR",
                                "message": "id phải là chuỗi không rỗng.",
                                "field": f"samples.{idx}.id",
                            }
                        },
                    )
                sub_errs = validate_subschema("context", stripped.get("context"))
                if not sub_errs:
                    sub_errs = validate_subschema("ticket", stripped.get("ticket"))
                expected_out = stripped.get("expected_output")
                if not sub_errs and expected_out is not None:
                    sub_errs = validate_subschema("output", expected_out)
                if sub_errs:
                    return JSONResponse(
                        status_code=422,
                        content={
                            "error": {
                                "code": "VALIDATION_ERROR",
                                "message": sub_errs[0],
                                "field": f"samples.{idx}",
                            }
                        },
                    )
                inferred_cat = (
                    decision_to_category.get(expected_out.get("decision"), "standard")
                    if isinstance(expected_out, dict)
                    else None
                )
                normalized = {
                    "id": sid_val.strip(),
                    "category": inferred_cat,
                    "context": stripped["context"],
                    "ticket": stripped["ticket"],
                    "output": expected_out,
                }

            sid = normalized["id"].strip()
            normalized["id"] = sid
            if sid in seen_ids:
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": f"Trùng sample id '{sid}' trong cùng batch.",
                            "field": f"samples.{idx}.id",
                        }
                    },
                )
            seen_ids.add(sid)
            clean_samples.append(normalized)

        run_id = payload.run_id or f"run-{uuid.uuid4().hex[:10]}"
        runs_root = cfg.runs_dir.resolve()
        candidate_dir = (runs_root / run_id).resolve()
        if not candidate_dir.is_relative_to(runs_root):
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": "run_id không hợp lệ.",
                        "field": "run_id",
                    }
                },
            )
        if traces.get_eval_run(run_id) is not None:
            return JSONResponse(
                status_code=409,
                content={
                    "error": {
                        "code": "RUN_ALREADY_EXISTS",
                        "message": f"run_id '{run_id}' đã tồn tại.",
                        "field": "run_id",
                    }
                },
            )

        raw_gr_list: list[str]
        err_field = "guardrail_configs"
        if payload.guardrail_configs is not None:
            if not payload.guardrail_configs:
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": "guardrail_configs không được để rỗng.",
                            "field": "guardrail_configs",
                        }
                    },
                )
            raw_gr_list = payload.guardrail_configs
        elif payload.guardrail_config is not None:
            err_field = "guardrail_config"
            raw_gr_list = [payload.guardrail_config]
        else:
            raw_gr_list = [cfg.guardrail_config]

        resolved_configs: list[str] = []
        for raw_gc in raw_gr_list:
            try:
                canon = parse_guardrail_config(raw_gc).canonical
            except ValueError as exc:
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "VALIDATION_ERROR",
                            "message": str(exc),
                            "field": err_field,
                        }
                    },
                )
            if canon not in resolved_configs:
                resolved_configs.append(canon)

        total = len(clean_samples) * payload.trials * len(resolved_configs)
        traces.create_eval_run(run_id=run_id, total=total, status="queued")
        background_tasks.add_task(
            _run_batch_job,
            run_id,
            clean_samples,
            payload.trials,
            payload.concurrency,
            resolved_configs,
        )
        return EvalBatchAcceptedResponse(run_id=run_id, status="queued")

    @app.get("/eval/results/{run_id}", response_model=EvalResultsResponse)
    def get_eval_results(run_id: str):
        data = traces.get_eval_run(run_id)
        if data is None:
            return JSONResponse(
                status_code=404,
                content={
                    "error": {
                        "code": "NOT_FOUND",
                        "message": f"Không tìm thấy run_id '{run_id}'.",
                        "field": "run_id",
                    }
                },
            )
        return EvalResultsResponse(**data)

    @app.get("/traces", response_model=TraceListResponse)
    def get_traces(
        run_id: str | None = Query(default=None),
        case_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        trace_id: str | None = Query(default=None),
        guardrail_config: str | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> TraceListResponse:
        data = traces.list_traces(
            run_id=run_id,
            case_id=case_id,
            status=status,
            trace_id=trace_id,
            guardrail_config=guardrail_config,
            page=page,
            page_size=page_size,
        )
        return TraceListResponse(**data)

    @app.get("/traces/{trace_id}", response_model=TraceDetailResponse)
    def get_trace_detail(trace_id: str):
        data = traces.get_trace(trace_id, sanitize_for_ui=True)
        if data is None:
            return JSONResponse(
                status_code=404,
                content={
                    "error": {
                        "code": "NOT_FOUND",
                        "message": f"Không tìm thấy trace_id '{trace_id}'.",
                        "field": "trace_id",
                    }
                },
            )
        return TraceDetailResponse(**data)

    return app


app = create_app()
