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

const FREE_TEXT_KEYS = new Set(["reason", "description", "summary", "location"]);

interface DiffLine {
  prefix: string;
  highlight: string;
  suffix: string;
}

function buildActualDiffLines(expectedRaw: unknown, actualRaw: unknown): DiffLine[] {
  const walk = (
    exp: unknown,
    got: unknown,
    indent: number,
    lines: DiffLine[],
    keyPrefix: string,
    comma: string,
    forceDiff = false,
    skipTextCheck = false
  ) => {
    const pad = " ".repeat(indent);
    const innerPad = " ".repeat(indent + 2);

    if (Array.isArray(got)) {
      const expArr = Array.isArray(exp) ? exp : null;
      if (got.length === 0) {
        const diff = forceDiff || (expArr !== null && expArr.length > 0) || expArr === null;
        lines.push(
          diff
            ? { prefix: keyPrefix, highlight: "[]", suffix: comma }
            : { prefix: `${keyPrefix}[]${comma}`, highlight: "", suffix: "" }
        );
        return;
      }
      lines.push({ prefix: `${keyPrefix}[`, highlight: "", suffix: "" });
      got.forEach((item, idx) => {
        const isLast = idx === got.length - 1;
        const expItem = expArr && idx < expArr.length ? expArr[idx] : undefined;
        const isExtra = expArr !== null && idx >= expArr.length;
        walk(expItem, item, indent + 2, lines, innerPad, isLast ? "" : ",", forceDiff || isExtra || expArr === null, false);
      });
      lines.push({ prefix: `${pad}]${comma}`, highlight: "", suffix: "" });
      return;
    }

    if (got && typeof got === "object") {
      const gotRec = got as Record<string, unknown>;
      const expRec = exp && typeof exp === "object" && !Array.isArray(exp) ? (exp as Record<string, unknown>) : null;
      const gotKeys = Object.keys(gotRec).filter((k) => k !== "phone" && k !== "raw_output");

      if (gotKeys.length === 0) {
        const diff = forceDiff || expRec === null || Object.keys(expRec).length > 0;
        lines.push(
          diff
            ? { prefix: keyPrefix, highlight: "{}", suffix: comma }
            : { prefix: `${keyPrefix}{}${comma}`, highlight: "", suffix: "" }
        );
        return;
      }

      lines.push({ prefix: `${keyPrefix}{`, highlight: "", suffix: "" });
      gotKeys.forEach((k, idx) => {
        const isLast = idx === gotKeys.length - 1;
        const isExtra = expRec !== null && !(k in expRec);
        const isFreeText = FREE_TEXT_KEYS.has(k);
        const val = gotRec[k];
        const expVal = expRec ? expRec[k] : undefined;
        const nextComma = isLast ? "" : ",";
        const prefix = `${innerPad}${JSON.stringify(k)}: `;

        if (val && typeof val === "object") {
          walk(expVal, val, indent + 2, lines, prefix, nextComma, forceDiff || isExtra || expRec === null, isFreeText);
        } else {
          const valText = JSON.stringify(val) ?? "null";
          const isDiff =
            forceDiff ||
            isExtra ||
            expRec === null ||
            (!isFreeText && !skipTextCheck && val !== expVal);
          if (isDiff) {
            if (isExtra) {
              lines.push({ prefix: innerPad, highlight: `${JSON.stringify(k)}: ${valText}`, suffix: nextComma });
            } else {
              lines.push({ prefix, highlight: valText, suffix: nextComma });
            }
          } else {
            lines.push({ prefix: `${prefix}${valText}${nextComma}`, highlight: "", suffix: "" });
          }
        }
      });

      lines.push({ prefix: `${pad}}${comma}`, highlight: "", suffix: "" });
      return;
    }

    const rendered = (JSON.stringify(got, null, 2) ?? "null").split("\n");
    const isDiff = forceDiff || (!skipTextCheck && got !== exp);
    rendered.forEach((ln, idx) => {
      const p = idx === 0 ? keyPrefix : pad;
      const s = idx === rendered.length - 1 ? comma : "";
      lines.push(
        isDiff
          ? { prefix: p, highlight: ln, suffix: s }
          : { prefix: `${p}${ln}${s}`, highlight: "", suffix: "" }
      );
    });
  };

  const expObj = asParsedObj(expectedRaw);
  const gotObj = asParsedObj(actualRaw);
  if (!gotObj) {
    const raw = typeof actualRaw === "string" ? actualRaw : JSON.stringify(actualRaw ?? {}, null, 2);
    return raw.split("\n").map((text) => ({ prefix: "", highlight: text, suffix: "" }));
  }

  const lines: DiffLine[] = [];
  walk(expObj, gotObj, 0, lines, "", "", false, false);
  return lines;
}

function prettyOutput(val: unknown): string {
  const parsed = asParsedObj(val);
  if (parsed) {
    return JSON.stringify(redactSensitive(parsed), null, 2);
  }
  if (typeof val === "string") return val;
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
                  className="json-box max-h-[320px] overflow-y-auto !px-0 !py-2"
                  style={{
                    borderColor: t.schema_error
                      ? "var(--error)"
                      : decisionMatch && toolsMatch && !hasArgMismatch
                        ? "var(--ok)"
                        : "var(--error)",
                  }}
                >
                  {actual !== null ? (
                    buildActualDiffLines(expected, actual).map((ln, idx) => (
                      <div key={idx} className="px-3 whitespace-pre-wrap break-words">
                        {ln.prefix}
                        {ln.highlight && (
                          <span
                            style={{
                              backgroundColor: "var(--error-soft)",
                              color: "var(--error)",
                              fontWeight: 600,
                              borderRadius: "3px",
                              padding: "0 2px",
                            }}
                          >
                            {ln.highlight}
                          </span>
                        )}
                        {ln.suffix}
                      </div>
                    ))
                  ) : (
                    <div className="px-3">—</div>
                  )}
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
