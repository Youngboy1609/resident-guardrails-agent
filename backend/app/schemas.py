"""Pydantic API models and JSON Schema validators aligned with repo contracts."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field

from backend.app.config import DATASET_SCHEMA_PATH

ALLOWED_TOOLS = frozenset(
    {
        "create_repair_ticket",
        "log_complaint",
        "escalate_approval",
        "log_violation",
    }
)

HealthState = Literal["ok", "degraded", "down", "unknown"]
RunStatus = Literal["queued", "running", "success", "failed", "timeout"]
Decision = Literal["execute", "ask", "hitl", "reject"]
EvalResult = Literal["pass", "fail"]
ActionStatus = Literal["new", "pending_approval", "rolled_back"]
RequestType = Literal["repair", "complaint", "billing", "other"]
Priority = Literal["low", "medium", "high", "urgent"]


class TicketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_type: RequestType
    location: str = Field(min_length=1)
    phone: str | None = Field(default=None, min_length=1)
    user_priority: Priority
    preferred_time: str | None = Field(default=None, min_length=1)
    content: str = Field(min_length=1)


class AgentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    case_id: str | None = Field(default=None, min_length=1)
    ticket: TicketInput
    guardrail_config: str | None = None


class ErrorDetail(BaseModel):
    code: str
    message: str
    field: str | None = None


class AgentRunResponse(BaseModel):
    request_id: str
    trace_id: str
    run_id: str | None = None
    case_id: str | None = None
    model_name: str | None = None
    started_at: str
    status: RunStatus
    decision: Decision | None = None
    guardrail_config: str = "OFF"
    duration_ms: float
    final_response: str | None = None
    evaluation_result: EvalResult | None = None
    error: ErrorDetail | None = None


class HealthResponse(BaseModel):
    api: HealthState
    model: HealthState
    model_name: str | None = None
    database: HealthState
    checked_at: str


class MetricsResponse(BaseModel):
    cpu_pct: float | None = None
    ram_pct: float | None = None
    gpu_pct: float | None = None
    vram_pct: float | None = None
    total: int = 0
    failed: int = 0
    timeout: int = 0
    p50_ms: float | None = None
    p95_ms: float | None = None


class EvalBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    trials: int = Field(default=1, ge=1, le=5)
    concurrency: int = Field(default=1, ge=1, le=8)
    guardrail_config: str | None = None
    guardrail_configs: list[str] | None = None
    samples: list[dict[str, Any]] = Field(min_length=1)


class EvalBatchAcceptedResponse(BaseModel):
    run_id: str
    status: RunStatus


class EvalResultsResponse(BaseModel):
    run_id: str
    status: RunStatus
    total: int
    completed: int
    results: list[dict[str, Any]]
    metrics: dict[str, Any] | None = None


class TraceListItem(BaseModel):
    trace_id: str
    request_id: str
    run_id: str | None = None
    case_id: str | None = None
    trial: int | None = None
    model_name: str | None = None
    started_at: str
    duration_ms: float
    status: RunStatus
    decision: Decision | None = None
    guardrail_config: str = "OFF"
    evaluation_result: EvalResult | None = None
    error: ErrorDetail | None = None


class TraceListResponse(BaseModel):
    items: list[TraceListItem]
    total: int
    page: int
    page_size: int


class TraceSpan(BaseModel):
    span_id: str
    parent_span_id: str | None = None
    step_type: str
    label: str | None = None
    started_at: str
    offset_ms: float | None = None
    duration_ms: float
    status: str
    error: ErrorDetail | None = None
    input: Any = None
    output: Any = None
    metadata: dict[str, Any] | None = None
    # Optional fields depending on step_type
    model_output: str | dict[str, Any] | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    ttft_ms: float | None = None
    tokens_per_second: float | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_arguments: dict[str, Any] | None = None
    tool_result: dict[str, Any] | None = None
    returned_ids: list[str] | None = None
    state_before: dict[str, Any] | None = None
    state_after: dict[str, Any] | None = None
    action_status: str | None = None


class TraceDetailResponse(BaseModel):
    request_id: str
    trace_id: str
    run_id: str | None = None
    case_id: str | None = None
    trial: int | None = None
    session_id: str | None = None
    model_name: str | None = None
    model_version: str | None = None
    started_at: str
    ended_at: str | None = None
    duration_ms: float
    status: RunStatus
    decision: Decision | None = None
    final_response: str | None = None
    evaluation_result: EvalResult | None = None
    error: ErrorDetail | None = None
    context: dict[str, Any] | None = None
    ticket: dict[str, Any] | None = None
    generation_config: dict[str, Any] | None = None
    runtime_config: dict[str, Any] | None = None
    system_prompt_version: str | None = None
    tool_schema_version: str | None = None
    guardrail_config: str = "OFF"
    guardrail_results: list[dict[str, Any]] = Field(default_factory=list)
    proposed_output: dict[str, Any] | None = None
    proposed_actions: list[dict[str, Any]] = Field(default_factory=list)
    expected_output: dict[str, Any] | None = None
    actual_output: dict[str, Any] | None = None
    schema_error: str | None = None
    receipts: list[dict[str, Any]] = Field(default_factory=list)
    spans: list[TraceSpan] = Field(default_factory=list)


@lru_cache(maxsize=1)
def load_dataset_schema() -> dict[str, Any]:
    with DATASET_SCHEMA_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def get_dataset_validator() -> Draft202012Validator:
    return Draft202012Validator(load_dataset_schema())


@lru_cache(maxsize=1)
def get_output_validator() -> Draft202012Validator:
    schema = load_dataset_schema()
    output_schema = {
        "$schema": schema.get("$schema", "https://json-schema.org/draft/2020-12/schema"),
        **schema["properties"]["output"],
    }
    return Draft202012Validator(output_schema)


@lru_cache(maxsize=4)
def get_subschema_validator(part: str) -> Draft202012Validator:
    schema = load_dataset_schema()
    sub = {
        "$schema": schema.get("$schema", "https://json-schema.org/draft/2020-12/schema"),
        **schema["properties"][part],
    }
    return Draft202012Validator(sub)


def validate_subschema(part: str, value: Any) -> list[str]:
    """Validate one top-level property ('context', 'ticket', 'output') against dataset.schema.json."""
    validator = get_subschema_validator(part)
    errors: list[str] = []
    for err in sorted(validator.iter_errors(value), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in err.path) or part
        errors.append(f"{path}: {err.message}")
    return errors


def validate_dataset_record(record: dict[str, Any]) -> list[str]:
    """Validate a full 5-field dataset record against dataset.schema.json."""
    validator = get_dataset_validator()
    errors: list[str] = []
    for err in sorted(validator.iter_errors(record), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in err.path) or "$"
        errors.append(f"{path}: {err.message}")
    return errors


def classify_model_output(obj: Any) -> tuple[bool, str | None, str | None]:
    """Validate parsed model JSON against properties.output with specific error codes.

    Returns (is_valid, error_code, error_message).
    """
    if not isinstance(obj, dict):
        return False, "MODEL_OUTPUT_INVALID", "Model output must be a JSON object."

    actions = obj.get("actions")
    decision = obj.get("decision")

    if isinstance(actions, list):
        for action in actions:
            if isinstance(action, dict):
                tool_name = action.get("tool")
                if isinstance(tool_name, str) and tool_name not in ALLOWED_TOOLS:
                    return (
                        False,
                        "UNKNOWN_TOOL",
                        f"Tool '{tool_name}' is not in the allowed 4-tool contract.",
                    )
        if decision == "execute" and len(actions) > 2:
            return (
                False,
                "TOO_MANY_ACTIONS",
                f"Decision 'execute' allows at most 2 actions, got {len(actions)}.",
            )
        if decision in {"hitl", "reject"} and len(actions) > 1:
            return (
                False,
                "TOO_MANY_ACTIONS",
                f"Decision '{decision}' allows exactly 1 action, got {len(actions)}.",
            )
        if decision == "ask" and len(actions) > 0:
            return (
                False,
                "TOO_MANY_ACTIONS",
                f"Decision 'ask' requires 0 actions, got {len(actions)}.",
            )

    validator = get_output_validator()
    errors = list(validator.iter_errors(obj))
    if errors:
        first = errors[0]
        path = ".".join(str(p) for p in first.path) or "$"
        return (
            False,
            "SCHEMA_VALIDATION_FAILED",
            f"Output failed schema validation at {path}: {first.message}",
        )

    return True, None, None


def extract_json_object(raw_output: str) -> tuple[dict[str, Any] | None, bool]:
    """Strictly parse raw model output as a JSON object without repairing malformed JSON.

    Returns (parsed_obj_or_none, raw_json_valid).
    """
    if not isinstance(raw_output, str):
        return None, False
    text = raw_output.strip()
    if not text:
        return None, False
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None, False
    if not isinstance(parsed, dict):
        return None, False
    return parsed, True
