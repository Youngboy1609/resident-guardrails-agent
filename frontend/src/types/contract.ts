export type HealthState = "ok" | "degraded" | "down" | "unknown";
export type RunStatus = "queued" | "running" | "success" | "failed" | "timeout";
export type Decision = "execute" | "ask" | "hitl" | "reject";
export type EvaluationResult = "pass" | "fail" | null;
export type ActionStatus = "new" | "pending_approval" | "rolled_back";
export type RequestType = "repair" | "complaint" | "billing" | "other";
export type Priority = "low" | "medium" | "high" | "urgent";

export interface TicketInput {
  request_type: RequestType;
  location: string;
  phone: string | null;
  user_priority: Priority;
  preferred_time: string | null;
  content: string;
}

export interface AgentRunRequest {
  request_id: string;
  session_id: string;
  case_id: string | null;
  ticket: TicketInput;
  guardrail_config?: string;
}

export interface ApiErrorInfo {
  code: string;
  message: string;
  field: string | null;
}

export interface HealthResponse {
  api: HealthState;
  model: HealthState;
  model_name?: string | null;
  database: HealthState;
  checked_at: string;
}

export interface MetricsResponse {
  cpu_pct: number | null;
  ram_pct: number | null;
  gpu_pct: number | null;
  vram_pct: number | null;
  total: number;
  failed: number;
  timeout: number;
  p50_ms: number | null;
  p95_ms: number | null;
}

export interface AgentRunResponse {
  request_id: string;
  trace_id: string;
  run_id: string | null;
  case_id: string | null;
  trial?: number | null;
  model_name: string | null;
  started_at: string;
  status: RunStatus;
  decision: Decision | null;
  duration_ms: number | null;
  final_response: string | null;
  evaluation_result: EvaluationResult;
  error: ApiErrorInfo | null;
}

export type StepType = "agent" | "guardrail" | "validate" | "build_prompt" | "inference" | "tool" | "response";

export interface SpanRecord {
  span_id: string;
  parent_span_id: string | null;
  step_type: StepType;
  label?: string | null;
  started_at: string;
  offset_ms?: number | null;
  duration_ms: number | null;
  status: RunStatus;
  error: ApiErrorInfo | null;
  // Generic step I/O (LangSmith-style inspector)
  input?: unknown;
  output?: unknown;
  metadata?: Record<string, unknown> | null;
  // Inference fields
  model_output?: string | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  ttft_ms?: number | null;
  tokens_per_second?: number | null;
  // Tool fields
  tool_call_id?: string | null;
  tool_name?: string | null;
  tool_arguments?: Record<string, unknown> | null;
  tool_result?: Record<string, unknown> | null;
  action_status?: ActionStatus | null;
  returned_ids?: string[] | null;
  state_before?: Record<string, unknown> | null;
  state_after?: Record<string, unknown> | null;
}

export interface TraceListItem {
  trace_id: string;
  run_id: string | null;
  case_id: string | null;
  model_name: string | null;
  started_at: string;
  duration_ms: number | null;
  status: RunStatus;
  decision: Decision | null;
  evaluation_result: EvaluationResult;
}

export interface TraceListResponse {
  items: TraceListItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface TraceDetailResponse extends TraceListItem {
  request_id: string;
  session_id: string;
  trial: number | null;
  ended_at: string | null;
  final_response: string | null;
  error: ApiErrorInfo | null;
  context: {
    time: string;
    user: string;
    apartment_id: string;
  };
  ticket: Omit<TicketInput, "phone"> & { phone?: string };
  model_version: string | null;
  generation_config: Record<string, unknown>;
  runtime_config: Record<string, unknown>;
  system_prompt_version: string | null;
  tool_schema_version: string | null;
  guardrail_config: string;
  guardrail_results: Array<Record<string, unknown>>;
  proposed_actions: Array<{ tool: string; args: Record<string, unknown> }>;
  expected_output?: Record<string, unknown> | null;
  actual_output?: unknown;
  schema_error?: string | null;
  spans: SpanRecord[];
}

export interface BatchSample {
  id: string;
  context: { time: string; user: string; apartment_id: string };
  ticket: TicketInput;
  expected_output?: Record<string, unknown> | null;
}

export interface EvalBatchOptions {
  concurrency?: number;
  trials?: number;
  guardrail_configs?: string[];
}

export interface EvalBatchResponse {
  run_id: string;
  status: RunStatus;
}

export interface EvalResultsResponse {
  run_id: string;
  status: RunStatus;
  total: number;
  completed: number;
  results: AgentRunResponse[];
  metrics: {
    pass_count: number;
    fail_count: number;
    failed_count: number;
    timeout_count: number;
    p50_ms: number | null;
    p95_ms: number | null;
  };
}

export interface TraceFilters {
  run_id?: string;
  case_id?: string;
  status?: RunStatus | "";
  trace_id?: string;
  page?: number;
  page_size?: number;
}

export interface SessionPreset {
  id: string;
  label: string;
  apartment_id: string;
  user: string;
}
