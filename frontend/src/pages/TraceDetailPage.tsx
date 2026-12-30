import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft } from "lucide-react";
import { getTraceDetail } from "../api/client";
import { fmtNull, redactSensitive } from "../lib/format";
import { DecisionBadge, EvalBadge, StatusBadge } from "../components/Badges";
import { LangSmithTraceView } from "../components/LangSmithTraceView";

function asParsedObj(val: unknown): Record<string, unknown> | null {
  if (!val) return null;
  if (typeof val === "string") {
    try {
      const p = JSON.parse(val);
      return p && typeof p === "object" && !Array.isArray(p) ? (p as Record<string, unknown>) : null;
    } catch {
      return null;
    }
  }
  return typeof val === "object" && !Array.isArray(val) ? (val as Record<string, unknown>) : null;
}

interface ParsedAction {
  tool: string;
  args: Record<string, unknown>;
}

function extractActions(obj: unknown): ParsedAction[] {
  const rec = asParsedObj(obj);
  if (!rec || !Array.isArray(rec.actions)) return [];
  return rec.actions
    .filter((a): a is Record<string, unknown> => Boolean(a && typeof a === "object" && !Array.isArray(a)))
    .map((a) => ({
      tool: typeof a.tool === "string" ? a.tool : typeof a.action === "string" ? `${a.action}?` : "?",
      args: a.args && typeof a.args === "object" && !Array.isArray(a.args) ? (a.args as Record<string, unknown>) : {},
    }));
}

function extractToolList(obj: unknown): string[] {
  return extractActions(obj).map((a) => a.tool);
}

const COMPACT_ARG_KEYS: Record<string, string[]> = {
  create_repair_ticket: ["apartment_id", "department", "category", "priority", "preferred_time", "phone"],
  log_complaint: ["department", "issue_type", "priority"],
  escalate_approval: ["department", "reason_code", "priority", "phone"],
  log_violation: ["violation_type", "priority"],
};

function getActionArgKeys(action: ParsedAction): string[] {
  const preferred = COMPACT_ARG_KEYS[action.tool];
  return preferred
    ? [...preferred, ...Object.keys(action.args).filter((k) => !preferred.includes(k) && k !== "description" && k !== "summary" && k !== "location")]
    : Object.keys(action.args).filter((k) => k !== "description" && k !== "summary" && k !== "location");
}

function argsEqual(key: string, expVal: unknown, gotVal: unknown): boolean {
  const ev = expVal ?? null;
  const gv = gotVal ?? null;
  if (key === "phone") {
    return (ev === null) === (gv === null);
  }
  return ev === gv;
}

function prettyOutput(val: unknown): string {
  if (typeof val === "string") {
    try {
      return JSON.stringify(JSON.parse(val), null, 2);
    } catch {
      return val;
    }
  }
  return JSON.stringify(redactSensitive(val ?? {}), null, 2);
}

export function TraceDetailPage() {
  const { traceId = "" } = useParams();
  const navigate = useNavigate();
  const handleBack = () => {
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) navigate(-1);
    else navigate("/traces?tab=details");
  };
  const q = useQuery({
    queryKey: ["trace", traceId],
    queryFn: () => getTraceDetail(traceId),
    enabled: Boolean(traceId),
  });

  if (q.isLoading) {
    return (
      <div className="py-12 text-center text-sm" style={{ color: "var(--muted)" }}>
        Đang tải trace…
      </div>
    );
  }

  if (q.isError || !q.data) {
    return (
      <div className="card p-6 flex flex-col items-start gap-3">
        <div className="text-sm font-semibold" style={{ color: "var(--error)" }}>
          Không tìm thấy trace <code className="font-mono-code">{traceId}</code>.
        </div>
        <button type="button" onClick={handleBack} className="btn btn-secondary">
          <ArrowLeft size={15} />
          Quay lại Kết quả chạy
        </button>
      </div>
    );
  }

  const t = q.data;
  const infSpan = t.spans.find((s) => s.step_type === "inference");
  const expected = t.expected_output ?? null;
  const actual = t.actual_output ?? (infSpan?.model_output ?? null);

  const expDecision = expected && typeof expected.decision === "string" ? expected.decision : null;
  const gotDecision = t.decision;
  const decisionMatch = expDecision !== null && expDecision === gotDecision;

  const expActions = extractActions(expected);
  const gotActions = extractActions(actual);
  const expTools = extractToolList(expected);
  const gotTools = extractToolList(actual);
  const toolsMatch = expected !== null && JSON.stringify(expTools) === JSON.stringify(gotTools);
  const hasArgMismatch =
    !toolsMatch ||
    expActions.some((ea, i) => {
      const ga = gotActions[i];
      if (!ga) return true;
      const keys = getActionArgKeys(ea);
      if (keys.some((k) => !argsEqual(k, ea.args[k], ga.args[k]))) return true;
      if ((ea.tool === "log_complaint" || ea.tool === "log_violation") && "phone" in ga.args) return true;
      return false;
    });
  const isArgsSchemaValid = !t.schema_error && !hasArgMismatch;

  return (
    <div className="flex flex-col gap-4">
      {/* Header gọn kiểu LangSmith */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" onClick={handleBack} className="btn btn-secondary !px-3" aria-label="Quay lại">
            <ArrowLeft size={16} />
          </button>
          <h1 className="text-2xl font-bold tracking-tight m-0">{t.trace_id}</h1>
          {t.error && (
            <span
              className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap"
              style={{ color: "var(--error)", backgroundColor: "var(--error-soft)" }}
            >
              <AlertTriangle size={13} />
              Lỗi
            </span>
          )}
          {t.schema_error && (
            <span
              className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap"
              style={{ color: "var(--error)", backgroundColor: "var(--error-soft)" }}
            >
              <AlertTriangle size={13} />
              Lỗi output
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={t.status} />
          <DecisionBadge decision={t.decision} />
          <EvalBadge result={t.evaluation_result} />
        </div>
      </div>

      {/* Thanh metadata 1 hàng */}
      <section className="card px-4 py-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs">
        <span>
          <span style={{ color: "var(--muted)" }}>Mã ticket: </span>
          <strong className="font-mono-code">{fmtNull(t.case_id)}</strong>
        </span>
        <span>
          <span style={{ color: "var(--muted)" }}>Batch: </span>
          <strong className="font-mono-code">{fmtNull(t.run_id)}</strong>
        </span>
        <span>
          <span style={{ color: "var(--muted)" }}>Phiên: </span>
          <strong className="font-mono-code">{t.context.apartment_id}</strong>
        </span>
        <span>
          <span style={{ color: "var(--muted)" }}>Guardrail: </span>
          <strong className="font-mono-code">{fmtNull(t.guardrail_config)}</strong>
        </span>
      </section>

      {/* So sánh với output mong muốn (chỉ dùng để xem trace, KHÔNG gửi vào model) */}
      {expected && (
        <section className="card p-4 flex flex-col gap-4">
          <h2 className="text-sm font-bold m-0">So sánh output mong muốn</h2>

          {/* Phần 1: Tóm tắt decision, tools, schema */}
          <div className="table-wrap border rounded-lg overflow-hidden" style={{ borderColor: "var(--border)" }}>
            <table className="data-table">
              <thead style={{ backgroundColor: "var(--surface-2)" }}>
                <tr>
                  <th>Tiêu chí</th>
                  <th>Mong muốn</th>
                  <th>Thực tế</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td className="font-semibold whitespace-nowrap">decision</td>
                  <td>{fmtNull(expDecision)}</td>
                  <td
                    style={
                      !decisionMatch
                        ? { color: "var(--error)", backgroundColor: "var(--error-soft)", fontWeight: 600 }
                        : undefined
                    }
                  >
                    {fmtNull(gotDecision)}
                  </td>
                </tr>
                <tr>
                  <td className="font-semibold whitespace-nowrap">tools</td>
                  <td>{expTools.length > 0 ? expTools.join(", ") : "[] (không gọi tool)"}</td>
                  <td
                    style={
                      !toolsMatch
                        ? { color: "var(--error)", backgroundColor: "var(--error-soft)", fontWeight: 600 }
                        : undefined
                    }
                  >
                    {gotTools.length > 0 ? gotTools.join(", ") : "[] (không gọi tool)"}
                  </td>
                </tr>
                <tr>
                  <td className="font-semibold whitespace-nowrap">args / schema</td>
                  <td>Hợp lệ</td>
                  <td
                    style={
                      !isArgsSchemaValid
                        ? { color: "var(--error)", backgroundColor: "var(--error-soft)", fontWeight: 600 }
                        : undefined
                    }
                  >
                    {isArgsSchemaValid ? "Hợp lệ" : "Không hợp lệ"}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          {/* Phần 2: Chi tiết JSON mong muốn / thực tế */}
          <div className="flex flex-col gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wide m-0" style={{ color: "var(--muted)" }}>
              Chi tiết
            </h3>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              <div>
                <div className="text-xs font-semibold mb-1.5" style={{ color: "var(--muted)" }}>
                  Mong muốn
                </div>
                <pre className="json-box max-h-[320px] overflow-y-auto">
                  {prettyOutput(expected)}
                </pre>
              </div>
              <div>
                <div className="text-xs font-semibold mb-1.5" style={{ color: "var(--muted)" }}>
                  Thực tế {t.schema_error ? "(có lỗi output)" : ""}
                </div>
                <pre
                  className="json-box max-h-[320px] overflow-y-auto"
                  style={{
                    borderColor: t.schema_error
                      ? "var(--error)"
                      : decisionMatch && toolsMatch && !hasArgMismatch
                        ? "var(--ok)"
                        : "var(--error)",
                  }}
                >
                  {actual !== null ? prettyOutput(actual) : "—"}
                </pre>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* LangSmith 2-pane Span Tree + Waterfall + Inspector */}
      <LangSmithTraceView spans={t.spans} totalDurationMs={t.duration_ms} />
    </div>
  );
}
