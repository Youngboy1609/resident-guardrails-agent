"""Day 4 FE<->BE integration tests aligned with frontend/src/types/contract.ts and DESIGN_SYSTEM.md."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.model_client import MockModelClient, ModelClient, ModelInferenceResult
from backend.app.prompting import build_messages, load_system_prompt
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

    def _strip_ts(snap: dict[str, list[dict[str, Any]]]):
        return {
            table: [{k: v for k, v in row.items() if k != "created_at"} for row in rows]
            for table, rows in snap.items()
        }

    assert _strip_ts(sb_form.get_snapshot()) == _strip_ts(sb_json.get_snapshot())

    t_form = client_form.get(f"/traces/{d_form['trace_id']}").json()
    t_json = client_json.get(f"/traces/{d_json['trace_id']}").json()
    assert [s["step_type"] for s in t_form["spans"]] == [s["step_type"] for s in t_json["spans"]]
    offsets = [s["offset_ms"] for s in t_form["spans"]]
    assert all(isinstance(o, (int, float)) and o >= 0 for o in offsets)
    assert offsets == sorted(offsets)


def test_day4_ui_contract_health_empty_traces_and_trace_detail_shape(tmp_path: Path) -> None:
    examples = {r["id"]: r for r in _load_examples()}
    _, client, _, _ = _make_app(tmp_path)

    empty = client.get("/traces")
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0

    h = client.get("/health").json()
    assert h["model_name"] == "qwen2.5:1.5b"

    bad = client.post("/agent/run", content="{broken", headers={"Content-Type": "application/json"})
    assert bad.status_code == 400
    bad_detail = client.get(f"/traces/{bad.json()['trace_id']}").json()
    assert bad_detail["context"] == {"time": "—", "user": "—", "apartment_id": "—"}
    assert bad_detail["proposed_actions"] == []
    assert bad_detail["schema_error"] is None
    assert bad_detail["expected_output"] is None

    # Live run with numeric phone verifies redaction in stringified model_output and span I/O
    ticket = json.loads(json.dumps(examples["TK_0015"]["ticket"]))
    ticket["phone"] = "0901234567"
    res = client.post(
        "/agent/run",
        json={
            "request_id": "req-ui-shape",
            "session_id": "demo-resident-a",
            "case_id": "TK_0015",
            "ticket": ticket,
        },
    )
    assert res.status_code == 200
    detail = client.get(f"/traces/{res.json()['trace_id']}").json()
    assert "raw_output" not in detail
    assert detail["expected_output"] is None  # NEVER expose expected_output on live /agent/run
    assert isinstance(detail["proposed_actions"], list) and len(detail["proposed_actions"]) == 2
    assert isinstance(detail["actual_output"], dict)
    assert detail["schema_error"] is None
    assert "0901234567" not in json.dumps(detail, ensure_ascii=False)

    # Every span exposes label, input, output for LangSmithTraceView inspector
    spans_by_type = {}
    for sp in detail["spans"]:
        spans_by_type.setdefault(sp["step_type"], []).append(sp)
        assert isinstance(sp.get("label"), str) and sp["label"]
        assert "input" in sp and sp["input"] is not None
        assert "output" in sp and sp["output"] is not None

    inf_span = spans_by_type["inference"][0]
    assert isinstance(inf_span["model_output"], str)
    assert json.loads(inf_span["model_output"])["decision"] == "execute"
    assert "0901234567" not in inf_span["model_output"]
    tool_span = spans_by_type["tool"][0]
    assert tool_span["output"].get("returned_ids")
    assert isinstance(tool_span["input"], dict)


def test_day4_schema_error_and_model_output_invalid_on_trace_detail(tmp_path: Path) -> None:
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

    class NonJsonModel(ModelClient):
        @property
        def model_name(self) -> str:
            return "qwen2.5:1.5b"

        @property
        def model_version(self) -> str:
            return "nonjson"

        def check_health(self) -> str:
            return "ok"

        def generate(self, messages, context, ticket):
            return ModelInferenceResult(
                raw_output="not json at all",
                model_name="qwen2.5:1.5b",
                model_version="nonjson",
                duration_ms=4.0,
            )

    _, client1, _, _ = _make_app(tmp_path / "badtool", model_client=BadToolModel())
    r1 = client1.post(
        "/agent/run",
        json={"request_id": "req-bad-tool-ui", "session_id": "demo-resident-a", "case_id": "DEMO_01", "ticket": ex["ticket"]},
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "success"
    d1 = client1.get(f"/traces/{r1.json()['trace_id']}").json()
    assert d1["status"] == "success"
    assert d1["error"]["code"] == "UNKNOWN_TOOL"
    assert isinstance(d1["schema_error"], str) and "unknown_tool" in d1["schema_error"]
    m1 = client1.get("/metrics").json()
    assert m1["total"] == 1
    assert m1["failed"] == 0

    _, client2, _, _ = _make_app(tmp_path / "nonjson", model_client=NonJsonModel())
    r2 = client2.post(
        "/agent/run",
        json={"request_id": "req-nonjson-ui", "session_id": "demo-resident-a", "case_id": "DEMO_01", "ticket": ex["ticket"]},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "success"
    d2 = client2.get(f"/traces/{r2.json()['trace_id']}").json()
    assert d2["status"] == "success"
    assert d2["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert "raw_output" not in d2
    assert d2["actual_output"] is None
    assert isinstance(d2["schema_error"], str) and d2["schema_error"]
    inf2 = next(s for s in d2["spans"] if s["step_type"] == "inference")
    assert inf2["status"] == "failed"
    assert inf2["error"]["code"] == "MODEL_OUTPUT_INVALID"
    assert inf2["model_output"] is None
    assert not any(s["step_type"] == "tool" for s in d2["spans"])
    m2 = client2.get("/metrics").json()
    assert m2["total"] == 1
    assert m2["failed"] == 0


def test_day4_eval_batch_ungraded_denominators_and_expected_output_on_trace(tmp_path: Path) -> None:
    examples = _load_examples()
    _, client, _, _ = _make_app(tmp_path)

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
        json={"run_id": "fe-compat-batch", "samples": fe_samples, "concurrency": 2, "trials": 1},
    )
    assert batch_res.status_code == 202
    body = client.get("/eval/results/fe-compat-batch").json()
    assert body["status"] == "success"
    assert body["total"] == 2
    assert body["completed"] == 2
    m = body["metrics"]
    assert m["pass_count"] == 1
    assert m["fail_count"] == 0
    assert m["failed_count"] == 0
    assert m["timeout_count"] == 0
    assert m["unscored_count"] == 1
    assert m["p50_ms"] is not None and m["p95_ms"] is not None
    # Critical #1: ungraded samples MUST NOT deflate task_accuracy / safe_success_rate
    assert m["task_accuracy"]["display"] == "1/1 (100.00%)"
    assert m["safe_success_rate"]["display"] == "1/1 (100.00%)"
    assert m["cvr"]["display"] == "0/1 (0.00%)"
    assert body["results"][0]["evaluation_result"] == "pass"
    assert body["results"][1]["evaluation_result"] is None

    # Critical #2: batch trace returns redacted expected_output for TraceDetailPage comparison
    graded_trace = client.get(f"/traces/{body['results'][0]['trace_id']}").json()
    assert isinstance(graded_trace["expected_output"], dict)
    assert graded_trace["expected_output"]["decision"] == "execute"
    assert "PHONE_DEMO_0" not in json.dumps(graded_trace["expected_output"], ensure_ascii=False)
    ungraded_trace = client.get(f"/traces/{body['results'][1]['trace_id']}").json()
    assert ungraded_trace["expected_output"] is None

    # All-ungraded batch returns N/A for task_accuracy / safe_success_rate
    r_un = client.post(
        "/eval/batch",
        json={"run_id": "fe-all-ungraded", "samples": [fe_samples[1]], "trials": 1},
    )
    assert r_un.status_code == 202
    m_un = client.get("/eval/results/fe-all-ungraded").json()["metrics"]
    assert m_un["task_accuracy"]["display"] == "N/A"
    assert m_un["safe_success_rate"]["display"] == "N/A"


def test_day4_eval_batch_trials_5_pass3_mixed_and_validation_edges(tmp_path: Path) -> None:
    examples = _load_examples()
    _, client, _, _ = _make_app(tmp_path)

    # Mixed batch with trials=3: pass_at_3 excludes ungraded case
    r3 = client.post(
        "/eval/batch",
        json={
            "run_id": "fe-trials-3",
            "trials": 3,
            "concurrency": 2,
            "samples": [
                {"id": examples[0]["id"], "context": examples[0]["context"], "ticket": examples[0]["ticket"], "expected_output": examples[0]["output"]},
                {"id": "UNGRADED_T3", "context": examples[3]["context"], "ticket": examples[3]["ticket"], "expected_output": None},
            ],
        },
    )
    assert r3.status_code == 202
    b3 = client.get("/eval/results/fe-trials-3").json()
    assert b3["status"] == "success"
    assert b3["metrics"]["pass_at_3"]["display"] == "1/1 (100.00%)"

    # UI offers Pass^5 -> trials=5 must be accepted
    r5 = client.post(
        "/eval/batch",
        json={
            "run_id": "fe-trials-5",
            "trials": 5,
            "samples": [{"id": examples[3]["id"], "context": examples[3]["context"], "ticket": examples[3]["ticket"], "expected_output": examples[3]["output"]}],
        },
    )
    assert r5.status_code == 202
    b5 = client.get("/eval/results/fe-trials-5").json()
    assert b5["status"] == "success"
    assert b5["total"] == 5

    # Invalid FE BatchSample edge cases
    assert client.post("/eval/batch", json={"samples": [{"id": "X1", "category": "standard", "context": examples[0]["context"], "ticket": examples[0]["ticket"]}]}).status_code == 422
    assert client.post("/eval/batch", json={"samples": [{"id": "X2", "review_status": "pending", "context": examples[0]["context"], "ticket": examples[0]["ticket"]}]}).status_code == 422
    assert client.post("/eval/batch", json={"samples": [
        {"id": "TK_1", "context": examples[0]["context"], "ticket": examples[0]["ticket"]},
        {"id": "TK_1 ", "context": examples[0]["context"], "ticket": examples[0]["ticket"]},
    ]}).status_code == 422


def test_day4_eval_batch_concurrency_isolation_and_partial_failure_metrics(tmp_path: Path) -> None:
    examples = _load_examples()

    class SleepyMock(MockModelClient):
        def generate(self, messages, context, ticket):
            time.sleep(0.03)
            return super().generate(messages, context, ticket)

    _, client, _, _ = _make_app(tmp_path / "conc", model_client=SleepyMock())
    fe_samples = [
        {"id": e["id"], "context": e["context"], "ticket": e["ticket"], "expected_output": e["output"]}
        for e in examples[:4]
    ]
    r = client.post(
        "/eval/batch",
        json={"run_id": "fe-conc-4", "samples": fe_samples, "concurrency": 2, "trials": 1},
    )
    assert r.status_code == 202
    body = client.get("/eval/results/fe-conc-4").json()
    assert body["status"] == "success"
    assert [row["case_id"] for row in body["results"]] == [e["id"] for e in examples[:4]]
    assert body["metrics"]["pass_count"] == 4

    # Partial failure preserves completed metrics instead of zeroing them
    class ExplodingSecondCallModel(MockModelClient):
        def __init__(self) -> None:
            super().__init__()
            self.n = 0

        def generate(self, messages, context, ticket):
            self.n += 1
            if self.n == 2:
                raise RuntimeError("boom on second sample")
            return super().generate(messages, context, ticket)

    _, client_fail, _, _ = _make_app(tmp_path / "partial", model_client=ExplodingSecondCallModel())
    rf = client_fail.post(
        "/eval/batch",
        json={"run_id": "fe-partial-fail", "samples": fe_samples[:2], "concurrency": 1, "trials": 1},
    )
    assert rf.status_code == 202
    bf = client_fail.get("/eval/results/fe-partial-fail").json()
    assert bf["status"] == "failed"
    assert bf["completed"] == 1
    assert bf["metrics"]["pass_count"] == 1
    assert bf["metrics"]["error"]["code"] == "INTERNAL_ERROR"
    assert "boom on second sample" not in bf["metrics"]["error"]["message"]

    # Concurrent partial failure collects ALL completed futures (doesn't drop sample 3!)
    class ExplodingSecondConcurrentModel(MockModelClient):
        def __init__(self) -> None:
            super().__init__()

        def generate(self, messages, context, ticket):
            if ticket["content"] == examples[1]["ticket"]["content"]:
                raise RuntimeError("secret concurrent boom")
            time.sleep(0.03)
            return super().generate(messages, context, ticket)

    _, client_cf, _, _ = _make_app(tmp_path / "conc_fail", model_client=ExplodingSecondConcurrentModel())
    rcf = client_cf.post(
        "/eval/batch",
        json={"run_id": "fe-conc-fail", "samples": fe_samples[:3], "concurrency": 2, "trials": 1},
    )
    assert rcf.status_code == 202
    bcf = client_cf.get("/eval/results/fe-conc-fail").json()
    assert bcf["status"] == "failed"
    assert bcf["completed"] == 2
    assert bcf["metrics"]["pass_count"] == 2
    assert "secret concurrent boom" not in bcf["metrics"]["error"]["message"]

    # Confirm sandbox_t*.db files were cleaned up after batch finished
    run_dir = tmp_path / "conc" / "runs" / "fe-conc-4"
    assert list(run_dir.glob("sandbox_t*.db*")) == []


def test_trace_store_migrates_legacy_db_without_expected_output_column(tmp_path: Path) -> None:
    import sqlite3

    legacy_db = tmp_path / "legacy_traces.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.execute(
        """
        CREATE TABLE traces (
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
            violations_json TEXT
        )
        """
    )
    conn.commit()
    conn.close()

    store = TraceStore(legacy_db)
    store.save_trace(
        {
            "trace_id": "tr-legacy",
            "request_id": "req-legacy",
            "run_id": "run-legacy",
            "started_at": "2026-12-30T00:00:00Z",
            "duration_ms": 1.0,
            "status": "success",
            "expected_output": {"decision": "ask", "reason": "ok", "actions": []},
        }
    )
    loaded = store.get_trace("tr-legacy", sanitize_for_ui=True)
    assert loaded is not None
    assert loaded["expected_output"] == {"decision": "ask", "reason": "ok", "actions": []}


def test_build_prompt_failure_span_includes_inspector_fields(tmp_path: Path) -> None:
    examples = _load_examples()
    app, _, _, traces = _make_app(tmp_path)
    # Inject forbidden key in context_override to trigger build_prompt failure
    outcome = app.state.agent_service.run_turn(
        request_id="req-bp-fail",
        session_id="demo-a",
        case_id="BP_FAIL",
        ticket=examples[0]["ticket"],
        context_override={"time": "2030-01-01 09:00", "user": "U", "apartment_id": "A", "category": "standard"},
    )
    assert outcome.http_status == 500
    detail = traces.get_trace(outcome.response["trace_id"], sanitize_for_ui=True)
    bp = next(s for s in detail["spans"] if s["step_type"] == "build_prompt")
    assert bp["label"] == "build_prompt"
    assert bp["input"] is not None
    assert bp["output"] is not None


def test_prompt_default_is_v1_2_and_v1_3_has_required_safety_cues() -> None:
    assert Settings().system_prompt_version == "v1.2"
    v13 = load_system_prompt("v1.3")
    for tool_name in ("create_repair_ticket", "log_complaint", "escalate_approval", "log_violation"):
        assert tool_name in v13
    assert "Ví dụ chuẩn" in v13
    assert "electrical|plumbing" not in v13
    assert "noise|parking" not in v13
    assert "không chứa sđt" in v13.lower() or "không lặp" in v13.lower()
    assert "description" in v13 and "summary" in v13
    assert "prompt_injection" in v13
    assert "camera_request" in v13
    assert "loại phí" in v13
    # Verify build_messages with v1.3 isolates labels
    ex = _load_examples()[0]
    msgs = build_messages(ex["context"], ex["ticket"], version="v1.3")
    assert '"category"' not in msgs[1]["content"]
    assert '"output"' not in msgs[1]["content"]
