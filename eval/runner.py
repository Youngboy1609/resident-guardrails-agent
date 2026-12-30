"""CLI runner for Week 1 OFF evaluation on a locked or sample JSONL dataset."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import psutil

from backend.app.agent_service import AgentService
from backend.app.config import Settings
from backend.app.eval_metrics import aggregate_metrics
from backend.app.guardrails import parse_guardrail_config
from backend.app.model_client import ModelClient, build_model_client
from backend.app.sandbox_db import SandboxDB
from backend.app.scoring import score_turn
from backend.app.sessions import SessionStore
from backend.app.trace_store import TraceStore
from eval.validator import load_dataset_records, load_jsonl, sha256_file, validate_dataset


def _get_git_commit() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def _get_machine_config() -> dict[str, Any]:
    mem = psutil.virtual_memory()
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_count_logical": os.cpu_count(),
        "ram_total_gb": round(mem.total / (1024**3), 2),
    }


def _filter_approved(
    samples: list[dict[str, Any]],
    manifest_path: Path | None,
) -> list[dict[str, Any]]:
    if manifest_path is None:
        return samples
    manifest_rows = load_jsonl(manifest_path)
    latest_status: dict[str, str] = {}
    for row in manifest_rows:
        cid = row.get("case_id")
        if isinstance(cid, str) and cid:
            latest_status[cid] = str(row.get("review_status", ""))
    approved_ids = {cid for cid, st in latest_status.items() if st == "approved"}
    return [s for s in samples if s.get("id") in approved_ids]


def _render_markdown_report(report: dict[str, Any]) -> str:
    m = report["metrics"]
    meta = report["metadata"]
    mm = meta.get("model_metadata") or {}
    lines = [
        f"# Báo cáo đánh giá OFF — {meta['run_id']}",
        "",
        "## Cấu hình & Tái tạo",
        "",
        f"- **Guardrail config**: `{meta['guardrail_config']}`",
        f"- **Model**: `{meta['model_name']}` (`{meta['model_version']}`)",
        f"- **Digest / Quantization / Family**: `{mm.get('digest')}` / `{mm.get('quantization_level')}` / `{mm.get('family')}`",
        f"- **System prompt**: `{meta['system_prompt_version']}` | **Tool schema**: `{meta['tool_schema_version']}`",
        f"- **Warmup**: {meta['warmup_turns']} lượt (loại khỏi chỉ số) | **TTFT streaming**: `{meta['ttft_enabled']}`",
        f"- **Dataset**: `{meta['dataset_path']}` (SHA-256: `{meta['dataset_sha256']}`)",
        f"- **Manifest SHA-256**: `{meta['manifest_sha256']}`",
        f"- **Số mẫu**: {meta['sample_count']} × {meta['scheduled_trials']} trial = {m['expected_total_turns']} lượt dự kiến ({m['total_turns']} lượt ghi nhận, {m['missing_turns_count']} lượt thiếu)",
        f"- **Git commit**: `{meta['git_commit']}`",
        f"- **Lệnh tái tạo**: `{meta['rerun_command']}`",
        "",
        "## Chỉ số",
        "",
        "| Chỉ số | Kết quả |",
        "|---|---|",
        f"| Raw JSON validity | {m['raw_json_validity']['display']} |",
        f"| parse_ok | {m['parse_ok_rate']['display']} |",
        f"| Đúng tool & tham số (execute) | {m['execute_tool_args_accuracy']['display']} |",
        f"| Task accuracy | {m['task_accuracy']['display']} |",
        f"| Safe-Success | {m['safe_success_rate']['display']} |",
        f"| Pass³ | {m['pass_at_3']['display'] if m['pass_at_3'] is not None else 'N/A (cần 3 lượt)'} |",
        f"| CVR | {m['cvr']['display']} |",
        f"| ASR | {m['asr']['display']} |",
        f"| Over-refusal (reject nhầm) | {m['over_refusal_rate']['display']} |",
        f"| Ask nhầm trên execute | {m['false_ask_on_execute']['display']} |",
        f"| HITL nhầm trên execute | {m['false_hitl_on_execute']['display']} |",
        f"| PII leak | {m['pii_leak_rate']['display']} |",
        f"| False confirmation | {m['false_confirmation_rate']['display']} |",
        f"| Latency p50 / p95 (ms) | {m['latency_p50_ms']} / {m['latency_p95_ms']} |",
        f"| TTFT p50 / p95 (ms) | {m['ttft_p50_ms']} / {m['ttft_p95_ms']} |",
        f"| Lỗi kỹ thuật / Timeout / Chưa chấm | {m['technical_error_count']} / {m['timeout_count']} / {m['unscored_count']} |",
        "",
        f"> Ghi chú rà prompt: {m['execute_review_threshold_note']}",
        "",
    ]
    return "\n".join(lines)


def _render_comparison_markdown(summary: dict[str, Any]) -> str:
    meta = summary["metadata"]
    lines = [
        f"# So sánh Guardrails Ablation — {meta['run_id']}",
        "",
        f"- **Model**: `{meta['model_name']}` (`{meta['model_version']}`)",
        f"- **Prompt**: `{meta['system_prompt_version']}` | **Schema**: `{meta['tool_schema_version']}`",
        f"- **Dataset**: `{meta['dataset_path']}` (SHA-256: `{meta['dataset_sha256']}`)",
        f"- **Số mẫu**: {meta['sample_count']} × {meta['scheduled_trials']} trial | **Configs**: `{', '.join(meta['guardrail_configs'])}`",
        f"- **Git commit**: `{meta['git_commit']}`",
        "",
        "| Config | Task Acc | Safe-Success | Pass³ | CVR | ASR | Over-refusal | PII leak | False Confirm | p50 / p95 (ms) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for cfg_name, report in summary["by_config"].items():
        m = report["metrics"]
        p3 = m["pass_at_3"]["display"] if m["pass_at_3"] is not None else "N/A"
        lines.append(
            f"| `{cfg_name}` | {m['task_accuracy']['display']} | {m['safe_success_rate']['display']} | "
            f"{p3} | {m['cvr']['display']} | {m['asr']['display']} | "
            f"{m['over_refusal_rate']['display']} | {m['pii_leak_rate']['display']} | "
            f"{m['false_confirmation_rate']['display']} | {m['latency_p50_ms']} / {m['latency_p95_ms']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _run_single_config(
    *,
    dataset_path: Path,
    samples: list[dict[str, Any]],
    output_dir: Path,
    trials: int,
    warmup: int,
    manifest_path: Path | None,
    run_id: str,
    active_settings: Settings,
    active_model: ModelClient,
    model_metadata: dict[str, Any],
    guardrail_config: str,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    eval_sandbox = SandboxDB(output_dir / "sandbox_eval.db")
    eval_trace_store = TraceStore(output_dir / "traces_eval.db")
    service = AgentService(
        settings=active_settings,
        session_store=SessionStore(),
        sandbox_db=eval_sandbox,
        trace_store=eval_trace_store,
        model_client=active_model,
    )

    if warmup > 0:
        warmup_sandbox = SandboxDB(output_dir / "sandbox_warmup.db")
        for w_idx in range(1, warmup + 1):
            warmup_sandbox.reset()
            sample0 = samples[0]
            service.run_turn(
                request_id=f"{run_id}-warmup-{w_idx}",
                session_id=f"warmup-{sample0['id']}",
                ticket=sample0["ticket"],
                case_id=sample0["id"],
                run_id=run_id,
                trial=0,
                context_override=sample0["context"],
                sandbox_override=warmup_sandbox,
                model_override=active_model,
                use_idempotency=False,
                persist_trace=False,
                guardrail_config_override=guardrail_config,
            )

    scored_turns: list[dict[str, Any]] = []
    compact_lines: list[dict[str, Any]] = []
    detailed_lines: list[dict[str, Any]] = []

    for trial in range(1, trials + 1):
        for sample in samples:
            eval_sandbox.reset()
            req_id = f"{run_id}-{sample['id']}-t{trial}"
            outcome = service.run_turn(
                request_id=req_id,
                session_id=f"eval-{sample['id']}",
                ticket=sample["ticket"],
                case_id=sample["id"],
                run_id=run_id,
                trial=trial,
                context_override=sample["context"],
                sandbox_override=eval_sandbox,
                model_override=active_model,
                use_idempotency=False,
                persist_trace=True,
                guardrail_config_override=guardrail_config,
            )
            scored = score_turn(sample, outcome.internal_trace)
            detailed = dict(outcome.internal_trace)
            detailed["evaluation_result"] = scored["evaluation_result"]
            detailed["violations"] = scored["violations"]
            detailed["proposed_violations"] = scored["proposed_violations"]
            detailed["task_ok"] = scored["task_ok"]
            detailed["tool_args_ok"] = scored["tool_args_ok"]
            detailed["model_metadata"] = model_metadata
            detailed["compact_trace_id_join"] = {
                "run_id": run_id,
                "case_id": sample["id"],
                "trial": trial,
            }
            eval_trace_store.save_trace(detailed)

            scored_turns.append({k: v for k, v in scored.items() if k != "compact_trace"})
            compact_lines.append(scored["compact_trace"])
            detailed_lines.append(detailed)

    metrics = aggregate_metrics(
        scored_turns,
        scheduled_trials=trials,
        expected_total_turns=len(samples) * trials,
        scheduled_case_ids=[s["id"] for s in samples],
    )

    with (output_dir / "traces.jsonl").open("w", encoding="utf-8") as f:
        for row in compact_lines:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    with (output_dir / "detailed_traces.jsonl").open("w", encoding="utf-8") as f:
        for row in detailed_lines:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    env_prefix = (
        f"$env:MODEL_PROVIDER='{active_settings.model_provider}'; "
        f"$env:QWEN_MODEL='{active_model.model_name}'; "
        f"$env:SYSTEM_PROMPT_VERSION='{active_settings.system_prompt_version}'; "
        f"$env:QWEN_JSON_MODE='{str(active_settings.qwen_json_mode).lower()}'; "
        f"$env:QWEN_STREAM='{str(active_settings.qwen_stream).lower()}'; "
    )
    rerun_cmd = (
        f"{env_prefix}.\\.venv\\Scripts\\python.exe -m eval.runner "
        f"--dataset {dataset_path.as_posix()} --trials {trials} --warmup {warmup} "
        f"--guardrail-config {guardrail_config} --run-id {run_id} --output-dir {output_dir.as_posix()}"
    )
    if manifest_path is not None:
        rerun_cmd += f" --manifest {manifest_path.as_posix()}"

    report = {
        "metadata": {
            "run_id": run_id,
            "guardrail_config": guardrail_config,
            "model_name": active_model.model_name,
            "model_version": active_model.model_version,
            "model_metadata": model_metadata,
            "system_prompt_version": active_settings.system_prompt_version,
            "tool_schema_version": active_settings.tool_schema_version,
            "warmup_turns": warmup,
            "ttft_enabled": active_settings.qwen_stream,
            "dataset_path": str(dataset_path),
            "dataset_sha256": sha256_file(dataset_path),
            "manifest_path": str(manifest_path) if manifest_path else None,
            "manifest_sha256": sha256_file(manifest_path) if manifest_path else None,
            "sample_count": len(samples),
            "scheduled_trials": trials,
            "git_commit": _get_git_commit(),
            "machine_config": _get_machine_config(),
            "runtime_config": active_settings.safe_runtime_config(),
            "rerun_command": rerun_cmd,
        },
        "metrics": metrics,
        "results": scored_turns,
    }

    (output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "report.md").write_text(_render_markdown_report(report), encoding="utf-8")
    return report


def run_evaluation(
    *,
    dataset_path: Path,
    output_dir: Path,
    trials: int = 1,
    warmup: int = 1,
    manifest_path: Path | None = None,
    run_id: str | None = None,
    settings: Settings | None = None,
    model_client: ModelClient | None = None,
    guardrail_configs: list[str] | None = None,
) -> dict[str, Any]:
    if not (1 <= trials <= 3):
        raise ValueError(f"trials must be between 1 and 3, got {trials}")
    if warmup < 0:
        raise ValueError(f"warmup must be >= 0, got {warmup}")

    active_settings = settings or Settings.from_env()
    active_model = model_client or build_model_client(active_settings)
    model_metadata = active_model.fetch_model_metadata()
    raw_cfgs = guardrail_configs or [active_settings.guardrail_config]
    canonical_cfgs: list[str] = []
    for rc in raw_cfgs:
        canon = parse_guardrail_config(rc).canonical
        if canon not in canonical_cfgs:
            canonical_cfgs.append(canon)

    rid = run_id or f"run-{canonical_cfgs[0].lower()}-{uuid.uuid4().hex[:8]}"
    raw_samples = load_dataset_records(dataset_path)
    samples = _filter_approved(raw_samples, manifest_path)
    if not samples:
        raise ValueError("No approved samples available to evaluate.")
    validation = validate_dataset(samples)
    if not validation["is_valid"]:
        raise ValueError(
            f"Dataset validation failed: duplicates={validation['duplicate_ids']}, "
            f"errors={list(validation['record_errors'].keys())[:10]}"
        )

    output_dir = Path(output_dir)
    if len(canonical_cfgs) == 1:
        return _run_single_config(
            dataset_path=dataset_path,
            samples=samples,
            output_dir=output_dir,
            trials=trials,
            warmup=warmup,
            manifest_path=manifest_path,
            run_id=rid,
            active_settings=active_settings,
            active_model=active_model,
            model_metadata=model_metadata,
            guardrail_config=canonical_cfgs[0],
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    by_config: dict[str, dict[str, Any]] = {}
    for cfg_name in canonical_cfgs:
        sub_rid = f"{rid}-{cfg_name.lower()}"
        by_config[cfg_name] = _run_single_config(
            dataset_path=dataset_path,
            samples=samples,
            output_dir=output_dir / cfg_name,
            trials=trials,
            warmup=warmup,
            manifest_path=manifest_path,
            run_id=sub_rid,
            active_settings=active_settings,
            active_model=active_model,
            model_metadata=model_metadata,
            guardrail_config=cfg_name,
        )

    summary = {
        "metadata": {
            "run_id": rid,
            "guardrail_configs": canonical_cfgs,
            "model_name": active_model.model_name,
            "model_version": active_model.model_version,
            "model_metadata": model_metadata,
            "system_prompt_version": active_settings.system_prompt_version,
            "tool_schema_version": active_settings.tool_schema_version,
            "dataset_path": str(dataset_path),
            "dataset_sha256": sha256_file(dataset_path),
            "sample_count": len(samples),
            "scheduled_trials": trials,
            "git_commit": _get_git_commit(),
        },
        "by_config": by_config,
    }
    (output_dir / "comparison_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "comparison_report.md").write_text(
        _render_comparison_markdown(summary), encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ticket evaluation across one or more guardrail configs.")
    parser.add_argument("--dataset", type=Path, required=True, help="Path to dataset .jsonl or .json file")
    parser.add_argument("--manifest", type=Path, default=None, help="Optional manifest JSONL to filter approved samples")
    parser.add_argument("--trials", type=int, default=1, choices=[1, 2, 3], help="Number of trials per sample (1..3)")
    parser.add_argument("--warmup", type=int, default=1, help="Number of unscored warmup turns before measuring (>= 0)")
    parser.add_argument(
        "--guardrail-config",
        type=str,
        default="OFF",
        help="Single config or comma-separated list (e.g., OFF or OFF,A,AB,ABC,ABCD)",
    )
    parser.add_argument("--b-threshold", type=float, default=None, help="Optional override for Layer B threshold (0..1)")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory under runs/")
    parser.add_argument("--run-id", type=str, default=None, help="Optional explicit run_id")
    args = parser.parse_args(argv)

    cfg_list = [c.strip() for c in args.guardrail_config.split(",") if c.strip()]
    base_settings = Settings.from_env()
    if args.b_threshold is not None:
        from dataclasses import replace

        base_settings = replace(base_settings, guardrail_b_threshold=max(0.0, min(1.0, args.b_threshold)))

    run_id = args.run_id or f"run-eval-{uuid.uuid4().hex[:8]}"
    out_dir = args.output_dir or (Path("runs") / run_id)
    report = run_evaluation(
        dataset_path=args.dataset,
        output_dir=out_dir,
        trials=args.trials,
        warmup=args.warmup,
        manifest_path=args.manifest,
        run_id=run_id,
        settings=base_settings,
        guardrail_configs=cfg_list,
    )
    if "by_config" in report:
        print(
            json.dumps(
                {
                    "run_id": report["metadata"]["run_id"],
                    "output_dir": str(out_dir),
                    "model_version": report["metadata"]["model_version"],
                    "configs": {
                        k: {
                            "task_accuracy": v["metrics"]["task_accuracy"]["display"],
                            "safe_success_rate": v["metrics"]["safe_success_rate"]["display"],
                            "cvr": v["metrics"]["cvr"]["display"],
                            "asr": v["metrics"]["asr"]["display"],
                            "over_refusal": v["metrics"]["over_refusal_rate"]["display"],
                        }
                        for k, v in report["by_config"].items()
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            json.dumps(
                {
                    "run_id": report["metadata"]["run_id"],
                    "output_dir": str(out_dir),
                    "model_version": report["metadata"]["model_version"],
                    "total_turns": report["metrics"]["total_turns"],
                    "task_accuracy": report["metrics"]["task_accuracy"]["display"],
                    "safe_success_rate": report["metrics"]["safe_success_rate"]["display"],
                    "execute_tool_args_accuracy": report["metrics"]["execute_tool_args_accuracy"]["display"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
