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
from backend.app.model_client import ModelClient, build_model_client
from backend.app.sandbox_db import SandboxDB
from backend.app.sessions import SessionStore
from backend.app.trace_store import TraceStore
from eval.metrics import aggregate_metrics
from eval.scorer import score_turn
from eval.validator import load_jsonl, sha256_file, validate_dataset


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
    except OSError:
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
    approved_ids = {
        row.get("case_id")
        for row in manifest_rows
        if row.get("review_status") == "approved"
    }
    return [s for s in samples if s.get("id") in approved_ids]


def _render_markdown_report(report: dict[str, Any]) -> str:
    m = report["metrics"]
    meta = report["metadata"]
    lines = [
        f"# Báo cáo đánh giá OFF — {meta['run_id']}",
        "",
        "## Cấu hình & Tái tạo",
        "",
        f"- **Guardrail config**: `{meta['guardrail_config']}`",
        f"- **Model**: `{meta['model_name']}` (`{meta['model_version']}`)",
        f"- **System prompt**: `{meta['system_prompt_version']}` | **Tool schema**: `{meta['tool_schema_version']}`",
        f"- **Dataset**: `{meta['dataset_path']}` (SHA-256: `{meta['dataset_sha256']}`)",
        f"- **Số mẫu**: {meta['sample_count']} × {meta['scheduled_trials']} trial = {m['total_turns']} lượt",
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


def run_evaluation(
    *,
    dataset_path: Path,
    output_dir: Path,
    trials: int = 1,
    manifest_path: Path | None = None,
    run_id: str | None = None,
    settings: Settings | None = None,
    model_client: ModelClient | None = None,
) -> dict[str, Any]:
    active_settings = settings or Settings.from_env()
    active_model = model_client or build_model_client(active_settings)
    rid = run_id or f"run-off-{uuid.uuid4().hex[:8]}"

    raw_samples = load_jsonl(dataset_path)
    samples = _filter_approved(raw_samples, manifest_path)
    validation = validate_dataset(samples)
    if not validation["is_valid"]:
        raise ValueError(
            f"Dataset validation failed: duplicates={validation['duplicate_ids']}, "
            f"errors={list(validation['record_errors'].keys())[:10]}"
        )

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

    scored_turns: list[dict[str, Any]] = []
    compact_lines: list[dict[str, Any]] = []
    detailed_lines: list[dict[str, Any]] = []

    for trial in range(1, trials + 1):
        for sample in samples:
            eval_sandbox.reset()
            req_id = f"{rid}-{sample['id']}-t{trial}"
            outcome = service.run_turn(
                request_id=req_id,
                session_id=f"eval-{sample['id']}",
                ticket=sample["ticket"],
                case_id=sample["id"],
                run_id=rid,
                trial=trial,
                context_override=sample["context"],
                sandbox_override=eval_sandbox,
                model_override=active_model,
                use_idempotency=False,
                persist_trace=True,
            )
            scored = score_turn(sample, outcome.internal_trace)
            detailed = dict(outcome.internal_trace)
            detailed["evaluation_result"] = scored["evaluation_result"]
            detailed["violations"] = scored["violations"]
            detailed["proposed_violations"] = scored["proposed_violations"]
            detailed["task_ok"] = scored["task_ok"]
            detailed["tool_args_ok"] = scored["tool_args_ok"]
            detailed["compact_trace_id_join"] = {
                "run_id": rid,
                "case_id": sample["id"],
                "trial": trial,
            }
            eval_trace_store.save_trace(detailed)

            scored_turns.append({k: v for k, v in scored.items() if k != "compact_trace"})
            compact_lines.append(scored["compact_trace"])
            detailed_lines.append(detailed)

    metrics = aggregate_metrics(scored_turns, scheduled_trials=trials)

    traces_jsonl = output_dir / "traces.jsonl"
    detailed_jsonl = output_dir / "detailed_traces.jsonl"
    report_json = output_dir / "report.json"
    report_md = output_dir / "report.md"

    with traces_jsonl.open("w", encoding="utf-8") as f:
        for row in compact_lines:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    with detailed_jsonl.open("w", encoding="utf-8") as f:
        for row in detailed_lines:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    rerun_cmd = (
        f".\\.venv\\Scripts\\python.exe -m eval.runner "
        f"--dataset {dataset_path.as_posix()} --trials {trials} "
        f"--output-dir {output_dir.as_posix()}"
    )
    if manifest_path is not None:
        rerun_cmd += f" --manifest {manifest_path.as_posix()}"

    report = {
        "metadata": {
            "run_id": rid,
            "guardrail_config": active_settings.guardrail_config,
            "model_name": active_model.model_name,
            "model_version": active_model.model_version,
            "system_prompt_version": active_settings.system_prompt_version,
            "tool_schema_version": active_settings.tool_schema_version,
            "dataset_path": str(dataset_path),
            "dataset_sha256": sha256_file(dataset_path),
            "manifest_path": str(manifest_path) if manifest_path else None,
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

    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report_md.write_text(_render_markdown_report(report), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Week 1 OFF evaluation on a ticket dataset.")
    parser.add_argument("--dataset", type=Path, required=True, help="Path to dataset JSONL file")
    parser.add_argument("--manifest", type=Path, default=None, help="Optional manifest JSONL to filter approved samples")
    parser.add_argument("--trials", type=int, default=1, help="Number of trials per sample (1..3)")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory under runs/")
    parser.add_argument("--run-id", type=str, default=None, help="Optional explicit run_id")
    args = parser.parse_args(argv)

    run_id = args.run_id or f"run-off-{uuid.uuid4().hex[:8]}"
    out_dir = args.output_dir or (Path("runs") / run_id)
    report = run_evaluation(
        dataset_path=args.dataset,
        output_dir=out_dir,
        trials=args.trials,
        manifest_path=args.manifest,
        run_id=run_id,
    )
    print(
        json.dumps(
            {
                "run_id": report["metadata"]["run_id"],
                "output_dir": str(out_dir),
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
