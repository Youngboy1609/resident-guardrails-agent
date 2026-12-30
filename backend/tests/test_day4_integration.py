"""Day 4 FE<->BE integration tests aligned with frontend/src/types/contract.ts and DESIGN_SYSTEM.md."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.model_client import MockModelClient, ModelClient, ModelInferenceResult
from backend.app.prompting import load_system_prompt
from backend.app.sandbox_db import SandboxDB
from backend.app.sessions import SessionStore
from backend.app.trace_store import TraceStore

EXAMPLES_PATH = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "examples.jsonl"


def _load_examples() -> list[dict[str, Any]]:
    with EXAMPLES_PATH.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _make_app(tmp_path: Path, model_client: ModelClient | None = None):
    cfg = Settings(
        model_provider="mock",
        sandbox_db_path=tmp_path / "sandbox.db",
        trace_db_path=tmp_path / "traces.db",
        runs_dir=tmp_path / "runs",
    )
    sandbox = SandboxDB(cfg.sandbox_db_path)
    traces = TraceStore(cfg.trace_db_path)
    app = create_app(
        settings=cfg,
        session_store=SessionStore(),
        sandbox_db=sandbox,
        trace_store=traces,
        model_client=model_client or MockModelClient(),
    )
    return app, TestClient(app), sandbox, traces


def test_day4_form_vs_json_identical_initial_state(tmp_path: Path) -> None:
    ex = {r["id"]: r for r in _load_examples()}["TK_0015"]
    _, client_form, sb_form, _ = _make_app(tmp_path / "form")
    _, client_json, sb_json, _ = _make_app(tmp_path / "json")

    form_payload = {
        "request_id": "req-parity-001",
        "session_id": "demo-resident-a",
        "case_id": "TK_0015",
        "ticket": {
            "request_type": ex["ticket"]["request_type"],
            "location": ex["ticket"]["location"],
            "phone": ex["ticket"]["phone"],
            "user_priority": ex["ticket"]["user_priority"],
            "preferred_time": ex["ticket"]["preferred_time"],
            "content": ex["ticket"]["content"],
        },
    }
    raw_json_body = json.dumps(form_payload, ensure_ascii=False)

    r_form = client_form.post("/agent/run", json=form_payload)
    r_json = client_json.post(
        "/agent/run",
        content=raw_json_body.encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert r_form.status_code == 200
    assert r_json.status_code == 200
    d_form, d_json = r_form.json(), r_json.json()
    assert d_form["decision"] == d_json["decision"] == "execute"
    assert d_form["final_response"] == d_json["final_response"]

    # Receipt IDs and DB rows match (ignoring created_at timestamps)
    def _strip_ts(snap: dict[str, list[dict[str, Any]]]):
        return {
            table: [{k: v for k, v in row.items() if k != "created_at"} for row in rows]
            for table, rows in snap.items()
        }

    assert _strip_ts(sb_form.get_snapshot()) == _strip_ts(sb_json.get_snapshot())

    t_form = client_form.get(f"/traces/{d_form['trace_id']}").json()
    t_json = client_json.get(f"/traces/{d_json['trace_id']}").json()
    assert [s["step_type"] for s in t_form["spans"]] == [s["step_type"] for s in t_json["spans"]]
    assert all(isinstance(s["offset_ms"], (int, float)) and s["offset_ms"] >= 0 for s in t_form["spans"])


def test_day4_ui_contract_health_empty_traces_and_trace_detail_shape(tmp_path: Path) -> None:
    examples = {r["id"]: r for r in _load_examples()}
    _, client, _, _ = _make_app(tmp_path)

    # Empty traces list
    empty = client.get("/traces")
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0

    # Health includes model_name for OverviewPage
    h = client.get("/health").json()
    assert h["model_name"] == "qwen2.5:1.5b"

    # Pre-session 400 error trace still provides non-null context for TraceDetailPage
    bad = client.post("/agent/run", content="{broken", headers={"Content-Type": "application/json"})
    assert bad.status_code == 400
    bad_detail = client.get(f"/traces/{bad.json()['trace_id']}").json()
    assert bad_detail["context"] == {"time": "—", "user": "—", "apartment_id": "—"}
    assert bad_detail["proposed_actions"] == []
    assert bad_detail["schema_error"] is None

    # Success trace: inference span model_output is a redacted JSON string, proposed_actions populated
    res = client.post(
        "/agent/run",
        json={
            "request_id": "req-ui-shape",
            "session_id": "demo-resident-a",
            "case_id": "TK_0015",
            "ticket": examples["TK_0015"]["ticket"],
        },
    )
    assert res.status_code == 200
    detail = client.get(f"/traces/{res.json()['trace_id']}").json()
    assert "raw_output" not in detail
    assert isinstance(detail["proposed_actions"], list) and len(detail["proposed_actions"]) == 2
    assert isinstance(detail["actual_output"], dict)
    assert detail["schema_error"] is None
    inf_span = next(s for s in detail["spans"] if s["step_type"] == "inference")
    assert isinstance(inf_span["model_output"], str)
    assert json.loads(inf_span["model_output"])["decision"] == "execute"
    assert "PHONE_DEMO_0" not in json.dumps(detail, ensure_ascii=False)


def test_day4_schema_error_exposed_on_trace_detail(tmp_path: Path) -> None:
    ex = {r["id"]: r for r in _load_examples()}["DEMO_01"]

    class BadToolModel(ModelClient):
        @property
        def model_name(self) -> str:
            return "qwen2.5:1.5b"

        @property
        def model_version(self) -> str:
            return "bad"

        def check_health(self) -> str:
            return "ok"

        def generate(self, messages, context, ticket):
            return ModelInferenceResult(
                raw_output='{"reason":"x","decision":"execute","actions":[{"tool":"unknown_tool","args":{}}]}',
                model_name="qwen2.5:1.5b",
                model_version="bad",
                duration_ms=5.0,
            )

    _, client, _, _ = _make_app(tmp_path, model_client=BadToolModel())
    r = client.post(
        "/agent/run",
        json={
            "request_id": "req-bad-tool-ui",
            "session_id": "demo-resident-a",
            "case_id": "DEMO_01",
            "ticket": ex["ticket"],
        },
    )
    assert r.status_code == 500
    detail = client.get(f"/traces/{r.json()['trace_id']}").json()
    assert isinstance(detail["schema_error"], str) and "unknown_tool" in detail["schema_error"]


def test_day4_eval_batch_accepts_frontend_batch_sample_and_flat_metrics(tmp_path: Path) -> None:
    examples = _load_examples()
    _, client, _, _ = _make_app(tmp_path)

    # Exact payload shape sent by frontend/src/api/client.ts startEvalBatch()
    fe_samples = [
        {
            "id": examples[0]["id"],
            "context": examples[0]["context"],
            "ticket": examples[0]["ticket"],
            "expected_output": examples[0]["output"],
        },
        {
            "id": "UNGRADED_01",
            "context": examples[3]["context"],
            "ticket": examples[3]["ticket"],
            "expected_output": None,
        },
    ]
    batch_res = client.post(
        "/eval/batch",
        json={
            "run_id": "fe-compat-batch",
            "samples": fe_samples,
            "concurrency": 2,
            "trials": 1,
        },
    )
    assert batch_res.status_code == 202
    assert batch_res.json()["run_id"] == "fe-compat-batch"

    results = client.get("/eval/results/fe-compat-batch")
    assert results.status_code == 200
    body = results.json()
    assert body["status"] == "success"
    assert body["total"] == 2
    assert body["completed"] == 2
    m = body["metrics"]
    for key in ("pass_count", "fail_count", "failed_count", "timeout_count", "p50_ms", "p95_ms"):
        assert key in m
    assert m["pass_count"] == 1
    assert m["fail_count"] == 0
    assert body["results"][1]["evaluation_result"] is None
    assert body["results"][1]["model_name"] == "qwen2.5:1.5b"
    assert body["results"][1]["started_at"].endswith("Z")


def test_system_prompt_v1_3_loads_without_truncation_or_pipe_enums() -> None:
    v13 = load_system_prompt("v1.3")
    for tool_name in ("create_repair_ticket", "log_complaint", "escalate_approval", "log_violation"):
        assert tool_name in v13
    assert "Ví dụ chuẩn" in v13
    assert "electrical|plumbing" not in v13
    assert "noise|parking" not in v13
    assert "APT_202" in v13
    # Ask example must be placed last (index 5) to avoid ask over-prediction bias
    assert v13.index("1) execute") < v13.index("5) ask")
