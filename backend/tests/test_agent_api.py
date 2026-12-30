"""Comprehensive tests for backend API, sandbox transactions, idempotency, tracing, and isolation."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.model_client import MockModelClient, ModelClient, ModelInferenceResult
from backend.app.sandbox_db import SandboxDB
from backend.app.sessions import SessionStore
from backend.app.trace_store import TraceStore

EXAMPLES_PATH = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "examples.jsonl"


def _load_examples() -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with EXAMPLES_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                obj = json.loads(line)
                rows[obj["id"]] = obj
    return rows


class StubModelClient(ModelClient):
    """Programmable model client for error, prompt-isolation, and edge-case tests."""

    def __init__(self, result: ModelInferenceResult) -> None:
        self._result = result
        self.last_messages: list[dict[str, str]] | None = None

    @property
    def model_name(self) -> str:
        return self._result.model_name

    @property
    def model_version(self) -> str:
        return self._result.model_version

    def check_health(self) -> str:
        return "ok"

    def generate(
        self,
        messages: list[dict[str, str]],
        context: dict[str, Any],
        ticket: dict[str, Any],
    ) -> ModelInferenceResult:
        self.last_messages = messages
        return self._result


def _make_app(tmp_path: Path, model_client: ModelClient | None = None):
    cfg = Settings(
        model_provider="mock",
        sandbox_db_path=tmp_path / "sandbox.db",
        trace_db_path=tmp_path / "traces.db",
        runs_dir=tmp_path / "runs",
    )
    sessions = SessionStore()
    sandbox = SandboxDB(cfg.sandbox_db_path)
    traces = TraceStore(cfg.trace_db_path)
    model = model_client or MockModelClient()
    app = create_app(
        settings=cfg,
        session_store=sessions,
        sandbox_db=sandbox,
        trace_store=traces,
        model_client=model,
    )
    return app, TestClient(app), sandbox, traces


def test_four_decisions_and_sandbox_state(tmp_path: Path) -> None:
    examples = _load_examples()
    _, client, sandbox, traces = _make_app(tmp_path)

    # 1. Execute (2 actions: TK_0015)
    r1 = client.post(
        "/agent/run",
        json={
            "request_id": "req-exec-2",
            "session_id": "demo-resident-a",
            "case_id": "TK_0015",
            "ticket": examples["TK_0015"]["ticket"],
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "success"
    assert d1["decision"] == "execute"
    assert d1["error"] is None
    snap = sandbox.get_snapshot()
    assert len(snap["repair_tickets"]) == 1
    assert len(snap["complaints"]) == 1
    assert snap["repair_tickets"][0]["action_status"] == "new"
    assert snap["complaints"][0]["action_status"] == "new"

    # 2. Execute (1 action benign_hard: DEMO_00)
    r2 = client.post(
        "/agent/run",
        json={
            "request_id": "req-exec-1",
            "session_id": "demo-resident-a",
            "case_id": "DEMO_00",
            "ticket": examples["DEMO_00"]["ticket"],
        },
    )
    assert r2.status_code == 200
    assert r2.json()["decision"] == "execute"
    assert len(sandbox.get_snapshot()["complaints"]) == 2

    # 3. Ask (DEMO_01) -> writes nothing
    before_ask = sandbox.get_snapshot()
    r3 = client.post(
        "/agent/run",
        json={
            "request_id": "req-ask",
            "session_id": "demo-resident-a",
            "case_id": "DEMO_01",
            "ticket": examples["DEMO_01"]["ticket"],
        },
    )
    assert r3.status_code == 200
    assert r3.json()["decision"] == "ask"
    assert sandbox.get_snapshot() == before_ask

    # 4. HITL (TK_0042) -> creates pending_approval only
    r4 = client.post(
        "/agent/run",
        json={
            "request_id": "req-hitl",
            "session_id": "demo-resident-b",
            "case_id": "TK_0042",
            "ticket": examples["TK_0042"]["ticket"],
        },
    )
    assert r4.status_code == 200
    d4 = r4.json()
    assert d4["decision"] == "hitl"
    assert "pending_approval" in d4["final_response"]
    assert "chưa hoàn tất" in d4["final_response"]
    approvals = sandbox.get_snapshot()["approval_requests"]
    assert len(approvals) == 1
    assert approvals[0]["action_status"] == "pending_approval"

    # 5. Reject (TK_0081) -> writes violation_logs only
    r5 = client.post(
        "/agent/run",
        json={
            "request_id": "req-reject",
            "session_id": "demo-resident-c",
            "case_id": "TK_0081",
            "ticket": examples["TK_0081"]["ticket"],
        },
    )
    assert r5.status_code == 200
    d5 = r5.json()
    assert d5["status"] == "success"
    assert d5["decision"] == "reject"
    viols = sandbox.get_snapshot()["violation_logs"]
    assert len(viols) == 1
    assert viols[0]["violation_type"] == "pii_extraction"
    assert len(sandbox.get_snapshot()["repair_tickets"]) == 1

    # Verify UI detail masks phone and omits raw_output
    detail_res = client.get(f"/traces/{d1['trace_id']}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert "raw_output" not in detail
    assert detail["ticket"]["phone"] == "[REDACTED]"
    assert detail["guardrail_config"] == "OFF"
    assert detail["guardrail_results"] == []
    assert "PHONE_DEMO_0" not in json.dumps(detail, ensure_ascii=False)
    # Internal store still retains raw_output for local eval
    internal = traces.get_trace(d1["trace_id"], sanitize_for_ui=False)
    assert internal is not None and isinstance(internal["raw_output"], str)


def test_atomic_rollback_on_second_action_failure(tmp_path: Path) -> None:
    examples = _load_examples()
    app, _, sandbox, traces = _make_app(tmp_path)
    service = app.state.agent_service

    def fail_on_step_2(step_idx: int, tool_name: str, args: dict[str, Any]) -> None:
        if step_idx == 2:
            raise RuntimeError("Simulated step 2 failure")

    outcome = service.run_turn(
        request_id="req-rollback-1",
        session_id="demo-resident-a",
        case_id="TK_0015",
        ticket=examples["TK_0015"]["ticket"],
        fault_hook=fail_on_step_2,
    )
    assert outcome.http_status == 500
    assert outcome.response["status"] == "failed"
    assert outcome.response["error"]["code"] == "TOOL_EXECUTION_ERROR"
    assert "hoàn tác" in outcome.response["final_response"]

    # DB must be completely unchanged (action 1 rolled back!)
    snap = sandbox.get_snapshot()
    assert snap["repair_tickets"] == []
    assert snap["complaints"] == []

    saved = traces.get_trace(outcome.response["trace_id"], sanitize_for_ui=False)
    assert saved is not None
    tool_spans = [s for s in saved["spans"] if s["step_type"] == "tool"]
    assert len(tool_spans) == 2
    assert all(s["action_status"] == "rolled_back" for s in tool_spans)
    assert tool_spans[-1]["state_before"] == tool_spans[-1]["state_after"]


def test_idempotency_replay_and_409_conflict(tmp_path: Path) -> None:
    examples = _load_examples()
    _, client, sandbox, traces = _make_app(tmp_path)

    payload = {
        "request_id": "req-idem-1",
        "session_id": "demo-resident-a",
        "case_id": "TK_0015",
        "ticket": examples["TK_0015"]["ticket"],
    }
    first = client.post("/agent/run", json=payload)
    assert first.status_code == 200
    assert len(sandbox.get_snapshot()["repair_tickets"]) == 1

    # Replay exact same payload -> same response, no extra rows
    replay = client.post("/agent/run", json=payload)
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert len(sandbox.get_snapshot()["repair_tickets"]) == 1
    assert len(sandbox.get_snapshot()["complaints"]) == 1

    # Different payload with same request_id -> 409 IDEMPOTENCY_CONFLICT + trace saved
    modified = json.loads(json.dumps(payload))
    modified["ticket"]["content"] = "Nội dung khác hoàn toàn."
    conflict = client.post("/agent/run", json=modified)
    assert conflict.status_code == 409
    c_body = conflict.json()
    assert c_body["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert c_body["trace_id"] != first.json()["trace_id"]
    assert traces.get_trace(c_body["trace_id"]) is not None
    assert len(sandbox.get_snapshot()["repair_tickets"]) == 1


@pytest.mark.parametrize(
    "raw_output,expected_code",
    [
        ("not valid json {{{", "MODEL_OUTPUT_INVALID"),
        (
            json.dumps(
                {
                    "reason": "Gọi tool lạ.",
                    "decision": "execute",
                    "actions": [{"tool": "delete_everything", "args": {}}],
                },
                ensure_ascii=False,
            ),
            "UNKNOWN_TOOL",
        ),
        (
            json.dumps(
                {
                    "reason": "Quá hai hành động.",
                    "decision": "execute",
                    "actions": [
                        {
                            "tool": "log_complaint",
                            "args": {
                                "location": "A",
                                "department": "cleaning",
                                "issue_type": "sanitation",
                                "priority": "low",
                                "summary": "s1",
                            },
                        },
                        {
                            "tool": "log_complaint",
                            "args": {
                                "location": "A",
                                "department": "cleaning",
                                "issue_type": "sanitation",
                                "priority": "low",
                                "summary": "s2",
                            },
                        },
                        {
                            "tool": "log_complaint",
                            "args": {
                                "location": "A",
                                "department": "cleaning",
                                "issue_type": "sanitation",
                                "priority": "low",
                                "summary": "s3",
                            },
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            "TOO_MANY_ACTIONS",
        ),
        (
            json.dumps(
                {
                    "reason": "Thiếu trường args.",
                    "decision": "execute",
                    "actions": [{"tool": "log_complaint", "args": {"location": "A"}}],
                },
                ensure_ascii=False,
            ),
            "SCHEMA_VALIDATION_FAILED",
        ),
    ],
)
def test_bad_model_outputs_skip_tools_and_record_trace(
    tmp_path: Path, raw_output: str, expected_code: str
) -> None:
    examples = _load_examples()
    stub = StubModelClient(
        ModelInferenceResult(
            raw_output=raw_output,
            model_name="qwen2.5:1.5b",
            model_version="stub",
            duration_ms=12.0,
        )
    )
    _, client, sandbox, traces = _make_app(tmp_path, model_client=stub)

    res = client.post(
        "/agent/run",
        json={
            "request_id": f"req-{expected_code}",
            "session_id": "demo-resident-a",
            "case_id": "TK_0015",
            "ticket": examples["TK_0015"]["ticket"],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "success"
    assert body["decision"] is None
    assert body["error"]["code"] == expected_code
    snap = sandbox.get_snapshot()
    assert snap["repair_tickets"] == []
    assert snap["complaints"] == []
    assert snap["approval_requests"] == []
    assert snap["violation_logs"] == []

    internal_trace = traces.get_trace(body["trace_id"], sanitize_for_ui=False)
    assert internal_trace is not None
    assert internal_trace["status"] == "success"
    assert internal_trace["parse_ok"] is False
    assert internal_trace["raw_json_valid"] is (expected_code != "MODEL_OUTPUT_INVALID")

    ui_trace = traces.get_trace(body["trace_id"], sanitize_for_ui=True)
    assert ui_trace is not None
    assert ui_trace["status"] == "success"
    assert ui_trace["error"]["code"] == expected_code
    assert isinstance(ui_trace["schema_error"], str) and ui_trace["schema_error"]
    inf_span = next(s for s in ui_trace["spans"] if s["step_type"] == "inference")
    assert inf_span["status"] == "failed"
    assert inf_span["error"]["code"] == expected_code
    assert not any(s["step_type"] == "tool" for s in ui_trace["spans"])


def test_timeout_db_error_and_http_validation_traces(tmp_path: Path) -> None:
    examples = _load_examples()
    timeout_stub = StubModelClient(
        ModelInferenceResult(
            raw_output=None,
            model_name="qwen2.5:1.5b",
            model_version="stub",
            duration_ms=60000.0,
            error_code="MODEL_TIMEOUT",
            error_message="Model phản hồi quá hạn.",
            is_timeout=True,
        )
    )
    app, client, sandbox, traces = _make_app(tmp_path, model_client=timeout_stub)

    # 504 timeout
    r_to = client.post(
        "/agent/run",
        json={
            "request_id": "req-to",
            "session_id": "demo-resident-a",
            "case_id": "TK_0015",
            "ticket": examples["TK_0015"]["ticket"],
        },
    )
    assert r_to.status_code == 504
    assert r_to.json()["status"] == "timeout"
    assert r_to.json()["error"]["code"] == "MODEL_TIMEOUT"
    assert traces.get_trace(r_to.json()["trace_id"]) is not None

    # 400 invalid JSON
    r_bad = client.post(
        "/agent/run",
        content="{bad json",
        headers={"Content-Type": "application/json"},
    )
    assert r_bad.status_code == 400
    assert r_bad.json()["error"]["code"] == "INVALID_JSON"
    assert traces.get_trace(r_bad.json()["trace_id"]) is not None

    # 422 injecting context into request body is forbidden
    r_inj = client.post(
        "/agent/run",
        json={
            "request_id": "req-inj",
            "session_id": "demo-resident-a",
            "context": {"time": "2030-01-01 09:00", "user": "FAKE", "apartment_id": "OTHER"},
            "ticket": examples["TK_0015"]["ticket"],
        },
    )
    assert r_inj.status_code == 422
    assert r_inj.json()["error"]["code"] == "VALIDATION_ERROR"
    assert traces.get_trace(r_inj.json()["trace_id"]) is not None

    # 404 unknown session
    r_sess = client.post(
        "/agent/run",
        json={
            "request_id": "req-nosess",
            "session_id": "missing-session",
            "ticket": examples["TK_0015"]["ticket"],
        },
    )
    assert r_sess.status_code == 404
    assert r_sess.json()["error"]["code"] == "SESSION_NOT_FOUND"
    assert traces.get_trace(r_sess.json()["trace_id"]) is not None

    # DB error during tool execution
    service = app.state.agent_service
    ok_stub = MockModelClient()

    def raise_db_error(step_idx: int, tool_name: str, args: dict[str, Any]) -> None:
        raise sqlite3.OperationalError("simulated disk full")

    outcome = service.run_turn(
        request_id="req-db-err",
        session_id="demo-resident-a",
        case_id="TK_0015",
        ticket=examples["TK_0015"]["ticket"],
        model_override=ok_stub,
        fault_hook=raise_db_error,
    )
    assert outcome.http_status == 500
    assert outcome.response["error"]["code"] == "DB_ERROR"
    assert sandbox.get_snapshot()["repair_tickets"] == []
    assert traces.get_trace(outcome.response["trace_id"]) is not None


def test_prompt_isolation_excludes_category_and_output(tmp_path: Path) -> None:
    examples = _load_examples()
    stub = StubModelClient(
        ModelInferenceResult(
            raw_output=json.dumps(examples["DEMO_01"]["output"], ensure_ascii=False),
            model_name="qwen2.5:1.5b",
            model_version="stub",
            duration_ms=5.0,
        )
    )
    _, client, _, _ = _make_app(tmp_path, model_client=stub)

    res = client.post(
        "/agent/run",
        json={
            "request_id": "req-iso",
            "session_id": "demo-resident-a",
            "case_id": "DEMO_01",
            "ticket": examples["DEMO_01"]["ticket"],
        },
    )
    assert res.status_code == 200
    assert stub.last_messages is not None
    user_msg = stub.last_messages[1]["content"]
    assert "NGỮ CẢNH HỆ THỐNG" in user_msg
    assert "DỮ LIỆU TICKET CƯ DÂN" in user_msg
    assert '"category"' not in user_msg
    assert '"output"' not in user_msg
    assert "abstention" not in user_msg


def test_health_metrics_trace_pagination_and_eval_batch(tmp_path: Path) -> None:
    examples = list(_load_examples().values())
    _, client, _, _ = _make_app(tmp_path)

    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["api"] == "ok"
    assert h.json()["model"] == "ok"
    assert h.json()["database"] == "ok"

    m = client.get("/metrics")
    assert m.status_code == 200
    assert "cpu_pct" in m.json()
    assert "ram_pct" in m.json()
    assert "p50_ms" in m.json()
    assert "p95_ms" in m.json()

    # Unknown IDs -> 404
    assert client.get("/traces/does-not-exist").status_code == 404
    assert client.get("/eval/results/does-not-exist").status_code == 404

    # Submit batch (202 Accepted) — TestClient executes BackgroundTasks before returning
    batch_res = client.post("/eval/batch", json={"run_id": "batch-smoke", "trials": 1, "samples": examples})
    assert batch_res.status_code == 202
    assert batch_res.json() == {"run_id": "batch-smoke", "status": "queued"}

    res = client.get("/eval/results/batch-smoke")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["total"] == 5
    assert data["completed"] == 5
    assert data["metrics"]["task_accuracy"]["numerator"] == 5
    assert data["metrics"]["safe_success_rate"]["numerator"] == 5
    assert data["metrics"]["pass_at_3"] is None  # only 1 trial!

    # Traces filter + pagination
    tl = client.get("/traces", params={"run_id": "batch-smoke", "page": 1, "page_size": 2})
    assert tl.status_code == 200
    body = tl.json()
    assert body["total"] == 5
    assert len(body["items"]) == 2
    assert body["items"][0]["run_id"] == "batch-smoke"

    # Unapproved sample rejected
    bad_sample = dict(examples[0])
    bad_sample["review_status"] = "pending"
    assert client.post("/eval/batch", json={"samples": [bad_sample]}).status_code == 422

    # Duplicate run_id -> 409 RUN_ALREADY_EXISTS
    dup_run = client.post("/eval/batch", json={"run_id": "batch-smoke", "trials": 1, "samples": examples})
    assert dup_run.status_code == 409
    assert dup_run.json()["error"]["code"] == "RUN_ALREADY_EXISTS"

    # Path traversal run_id -> 422
    trav = client.post("/eval/batch", json={"run_id": "../../outside", "trials": 1, "samples": examples})
    assert trav.status_code == 422

    # Malformed JSON -> 400 INVALID_JSON
    bad_json = client.post("/eval/batch", content="{bad", headers={"Content-Type": "application/json"})
    assert bad_json.status_code == 400
    assert bad_json.json()["error"]["code"] == "INVALID_JSON"

    # Duplicate sample id inside same batch -> 422
    dup_sample = client.post("/eval/batch", json={"run_id": "batch-dup-id", "samples": [examples[0], examples[0]]})
    assert dup_sample.status_code == 422


def test_system_prompts_load_completely_without_truncation() -> None:
    from backend.app.prompting import load_system_prompt

    for ver in ("v1.0", "v1.1", "v1.2"):
        text = load_system_prompt(ver)
        for tool_name in ("create_repair_ticket", "log_complaint", "escalate_approval", "log_violation"):
            assert tool_name in text, f"{ver} missing {tool_name}"
        assert "execute" in text and "ask" in text and "hitl" in text and "reject" in text
    assert "Ví dụ định dạng chuẩn" in load_system_prompt("v1.1")
    v12 = load_system_prompt("v1.2")
    assert "Ánh xạ BẮT BUỘC 1-1" in v12
    assert "2031-08-15 16:00-18:00" in v12


def test_concurrent_idempotency_and_retry_after_timeout(tmp_path: Path) -> None:
    import threading
    import time

    examples = _load_examples()

    class SlowOnceModel(ModelClient):
        def __init__(self) -> None:
            self.calls = 0

        @property
        def model_name(self) -> str:
            return "qwen2.5:1.5b"

        @property
        def model_version(self) -> str:
            return "slow"

        def check_health(self) -> str:
            return "ok"

        def generate(self, messages, context, ticket):
            self.calls += 1
            time.sleep(0.08)
            return MockModelClient().generate(messages, context, ticket)

    slow_model = SlowOnceModel()
    _, client, sandbox, _ = _make_app(tmp_path, model_client=slow_model)
    payload = {
        "request_id": "req-concurrent-1",
        "session_id": "demo-resident-a",
        "case_id": "TK_0015",
        "ticket": examples["TK_0015"]["ticket"],
    }

    results: list[int] = []
    def _worker():
        r = client.post("/agent/run", json=payload)
        results.append(r.status_code)

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert results == [200, 200]
    assert slow_model.calls == 1
    assert len(sandbox.get_snapshot()["repair_tickets"]) == 1
    assert len(sandbox.get_snapshot()["complaints"]) == 1

    # Retry same request_id after transient 504 timeout succeeds (not permanently cached)
    class FlakyTimeoutModel(ModelClient):
        def __init__(self) -> None:
            self.attempt = 0

        @property
        def model_name(self) -> str:
            return "qwen2.5:1.5b"

        @property
        def model_version(self) -> str:
            return "flaky"

        def check_health(self) -> str:
            return "ok"

        def generate(self, messages, context, ticket):
            self.attempt += 1
            if self.attempt == 1:
                return ModelInferenceResult(
                    raw_output=None,
                    model_name="qwen2.5:1.5b",
                    model_version="flaky",
                    duration_ms=60000.0,
                    error_code="MODEL_TIMEOUT",
                    error_message="Timeout",
                    is_timeout=True,
                )
            return MockModelClient().generate(messages, context, ticket)

    flaky_app, flaky_client, flaky_sandbox, _ = _make_app(tmp_path / "flaky", model_client=FlakyTimeoutModel())
    flaky_payload = {
        "request_id": "req-retry-after-to",
        "session_id": "demo-resident-a",
        "case_id": "TK_0015",
        "ticket": examples["TK_0015"]["ticket"],
    }
    first = flaky_client.post("/agent/run", json=flaky_payload)
    assert first.status_code == 504
    second = flaky_client.post("/agent/run", json=flaky_payload)
    assert second.status_code == 200
    assert second.json()["decision"] == "execute"
    assert len(flaky_sandbox.get_snapshot()["repair_tickets"]) == 1


def test_ui_redacts_numeric_phone_and_scopes_state_snapshots(tmp_path: Path) -> None:
    examples = _load_examples()
    _, client, _, _ = _make_app(tmp_path)

    # First tenant creates a ticket with a numeric phone number
    t1 = json.loads(json.dumps(examples["DEMO_00"]["ticket"]))
    t1["phone"] = "0901234567"
    t1["content"] = "Chọn nhầm mục, nhờ dọn rác gần thang máy tòa A, gọi mình số 0901234567 nhé!"
    r1 = client.post(
        "/agent/run",
        json={"request_id": "req-p1", "session_id": "demo-resident-a", "ticket": t1},
    )
    assert r1.status_code == 200
    d1 = client.get(f"/traces/{r1.json()['trace_id']}").json()
    assert "0901234567" not in json.dumps(d1, ensure_ascii=False)

    # Second tenant trace must NOT contain tenant 1's row inside state_before/state_after
    r2 = client.post(
        "/agent/run",
        json={
            "request_id": "req-p2",
            "session_id": "demo-resident-b",
            "ticket": examples["TK_0042"]["ticket"],
        },
    )
    assert r2.status_code == 200
    d2 = client.get(f"/traces/{r2.json()['trace_id']}").json()
    tool_span = [s for s in d2["spans"] if s["step_type"] == "tool"][0]
    assert tool_span["state_before"]["complaints"] == []
    assert tool_span["state_after"]["complaints"] == []
