import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft } from "lucide-react";
import { getTraceDetail } from "../api/client";
import { fmtNull, redactSensitive } from "../lib/format";
import { compareActionArgs } from "../lib/metrics";
import { DecisionBadge, EvalBadge, StatusBadge } from "../components/Badges";
import { LangSmithTraceView } from "../components/LangSmithTraceView";

function extractToolList(obj: unknown): string[] {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return [];
  const acts = (obj as { actions?: unknown }).actions;
  if (!Array.isArray(acts)) return [];
  return acts
    .map((a) => (a && typeof a === "object" ? String((a as { tool?: unknown }).tool ?? "") : ""))
    .filter(Boolean);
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

  const expTools = extractToolList(expected);
  const gotTools = extractToolList(actual);
  const cmp = expected !== null ? compareActionArgs(expected, actual) : { toolsMatch: false, argsMatch: false, mismatches: [] };
  const toolsMatch = cmp.toolsMatch;
  const argsMatch = cmp.argsMatch;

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
                  <td className="font-semibold whitespace-nowrap">tham số (enum)</td>
                  <td>{cmp.mismatches.length === 0 ? "Khớp" : cmp.mismatches.map((m) => `${m.field}: ${String(m.expected)}`).join(" · ")}</td>
                  <td
                    style={
                      !argsMatch
                        ? { color: "var(--error)", backgroundColor: "var(--error-soft)", fontWeight: 600 }
                        : undefined
                    }
                  >
                    {!toolsMatch
                      ? "—"
                      : argsMatch
                        ? "Khớp"
                        : cmp.mismatches.map((m) => `${m.field}: ${String(m.actual)}`).join(" · ")}
                  </td>
                </tr>
                <tr>
                  <td className="font-semibold whitespace-nowrap">schema</td>
                  <td>Hợp lệ</td>
                  <td
                    style={
                      t.schema_error
                        ? { color: "var(--error)", backgroundColor: "var(--error-soft)", fontWeight: 600 }
                        : undefined
                    }
                  >
                    <div>{t.schema_error ? "Chưa hợp lệ" : "Hợp lệ"}</div>
                    {t.schema_error && (
                      <div className="text-xs font-normal mt-0.5">
                        {t.schema_error}
                      </div>
                    )}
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
                      : decisionMatch && toolsMatch && argsMatch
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
