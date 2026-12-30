import type {
  AgentRunRequest,
  AgentRunResponse,
  BatchSample,
  EvalBatchOptions,
  EvalBatchResponse,
  EvalResultsResponse,
  HealthResponse,
  HealthState,
  MetricsResponse,
  TraceDetailResponse,
  TraceFilters,
  TraceListResponse,
} from "../types/contract";
import { ApiClientError } from "./errors";
import {
  getAllLocalTraceDetails,
  getLocalEvalResults,
  getLocalHealth,
  getLocalMetrics,
  getLocalModelHealth,
  getLocalTraceDetail,
  getLocalTraces,
  runLocalAgent,
  startLocalEvalBatch,
} from "./localSessionAgent";

export { ApiClientError };

/**
 * VITE_USE_MOCK=true  -> Điều phối sang `localSessionAgent.ts` (đọc `LOCAL_MODEL_*` trong `.env`, lưu RAM phiên dev).
 * VITE_USE_MOCK=false -> Gọi backend API thật tại `VITE_API_BASE_URL` (không dùng proxy/agent cục bộ).
 */
export const USE_SESSION_MODEL = (import.meta.env.VITE_USE_MOCK ?? "true") !== "false";
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/+$/, "");

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body?.error;
    throw new ApiClientError(
      res.status,
      err?.code ?? `HTTP_${res.status}`,
      err?.message ?? `Lỗi HTTP ${res.status}`,
      err?.field ?? null
    );
  }
  return body as T;
}

export async function getModelHealth(): Promise<HealthState> {
  if (!USE_SESSION_MODEL) return "unknown";
  return getLocalModelHealth();
}

export async function getHealth(): Promise<HealthResponse> {
  if (USE_SESSION_MODEL) return getLocalHealth();
  return fetchJson<HealthResponse>(`${API_BASE_URL}/health`);
}

export async function getMetrics(): Promise<MetricsResponse> {
  if (USE_SESSION_MODEL) return getLocalMetrics();
  return fetchJson<MetricsResponse>(`${API_BASE_URL}/metrics`);
}

export async function runAgent(
  req: AgentRunRequest,
  contextOverride?: { time: string; user: string; apartment_id: string },
  expectedOutput?: Record<string, unknown> | null
): Promise<AgentRunResponse> {
  if (USE_SESSION_MODEL) return runLocalAgent(req, contextOverride, expectedOutput);
  return fetchJson<AgentRunResponse>(`${API_BASE_URL}/agent/run`, {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function startEvalBatch(
  samples: BatchSample[],
  options?: EvalBatchOptions
): Promise<EvalBatchResponse> {
  if (USE_SESSION_MODEL) return startLocalEvalBatch(samples, options);
  return fetchJson<EvalBatchResponse>(`${API_BASE_URL}/eval/batch`, {
    method: "POST",
    body: JSON.stringify({
      samples,
      ...(options?.concurrency ? { concurrency: options.concurrency } : {}),
      ...(options?.trials ? { trials: options.trials } : {}),
      ...(options?.guardrail_configs?.length ? { guardrail_configs: options.guardrail_configs } : {}),
    }),
  });
}

export async function getEvalResults(runId: string): Promise<EvalResultsResponse> {
  if (USE_SESSION_MODEL) return getLocalEvalResults(runId);
  return fetchJson<EvalResultsResponse>(`${API_BASE_URL}/eval/results/${encodeURIComponent(runId)}`);
}

export async function getTraces(filters: TraceFilters = {}): Promise<TraceListResponse> {
  if (USE_SESSION_MODEL) return getLocalTraces(filters);
  const q = new URLSearchParams();
  if (filters.run_id) q.set("run_id", filters.run_id);
  if (filters.case_id) q.set("case_id", filters.case_id);
  if (filters.status) q.set("status", filters.status);
  if (filters.trace_id) q.set("trace_id", filters.trace_id);
  q.set("page", String(filters.page ?? 1));
  q.set("page_size", String(Math.min(100, filters.page_size ?? 20)));
  return fetchJson<TraceListResponse>(`${API_BASE_URL}/traces?${q.toString()}`);
}

export async function getTraceDetail(traceId: string): Promise<TraceDetailResponse> {
  if (USE_SESSION_MODEL) return getLocalTraceDetail(traceId);
  return fetchJson<TraceDetailResponse>(`${API_BASE_URL}/traces/${encodeURIComponent(traceId)}`);
}

export async function getAllTraceDetails(): Promise<TraceDetailResponse[]> {
  if (USE_SESSION_MODEL) return getAllLocalTraceDetails();
  const list = await getTraces({ page: 1, page_size: 100 });
  const details = await Promise.all(list.items.map((i) => getTraceDetail(i.trace_id).catch(() => null)));
  return details.filter((d): d is TraceDetailResponse => d !== null);
}
