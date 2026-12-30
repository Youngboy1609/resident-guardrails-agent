import { useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Cpu,
  FileCheck,
  MessageSquare,
  Shield,
  ShieldCheck,
  Workflow,
  Wrench,
  XCircle,
} from "lucide-react";
import type { SpanRecord, StepType } from "../types/contract";
import { fmtMs, fmtNull, fmtVietnamTime, redactSensitive } from "../lib/format";
import { ActionStatusBadge, StatusBadge } from "./Badges";
import { StateDiff } from "./StateDiff";

const STEP_STYLE: Record<StepType, { icon: React.ReactNode; color: string; bar: string; fallback: string }> = {
  agent: {
    icon: <Workflow size={14} />,
    color: "var(--primary)",
    bar: "var(--primary)",
    fallback: "agent_run",
  },
  guardrail: {
    icon: <Shield size={14} />,
    color: "#0284c7",
    bar: "#0284c7",
    fallback: "guardrail",
  },
  validate: {
    icon: <ShieldCheck size={14} />,
    color: "var(--ok)",
    bar: "#16a34a",
    fallback: "validate",
  },
  build_prompt: {
    icon: <FileCheck size={14} />,
    color: "var(--muted)",
    bar: "#64748b",
    fallback: "build_prompt",
  },
  inference: {
    icon: <Cpu size={14} />,
    color: "#7c3aed",
    bar: "#7c3aed",
    fallback: "llm",
  },
  tool: {
    icon: <Wrench size={14} />,
    color: "var(--warn)",
    bar: "#d97706",
    fallback: "tool",
  },
  response: {
    icon: <MessageSquare size={14} />,
    color: "var(--primary)",
    bar: "var(--primary)",
    fallback: "response",
  },
};

function isInvalidValidateSpan(span: SpanRecord): boolean {
  if (span.step_type !== "validate") return false;
  if (!span.output || typeof span.output !== "object" || Array.isArray(span.output)) return false;
  return (span.output as { valid?: unknown }).valid === false;
}

function validateErrorText(span: SpanRecord): string | null {
  if (!isInvalidValidateSpan(span)) return null;
  const err = (span.output as { error?: unknown }).error;
  return typeof err === "string" && err.trim() ? err : "Output không hợp lệ theo schema.";
}

function statusDot(status: SpanRecord["status"], invalid = false) {
  if (invalid) return <XCircle size={13} style={{ color: "var(--error)" }} />;
  if (status === "success") return <CheckCircle2 size={13} style={{ color: "var(--ok)" }} />;
  if (status === "timeout") return <Clock size={13} style={{ color: "var(--warn)" }} />;
  if (status === "failed") return <XCircle size={13} style={{ color: "var(--error)" }} />;
  return <Clock size={13} style={{ color: "var(--muted)" }} />;
}

function formatBlock(value: unknown): string {
  if (typeof value === "string") return value;
  return JSON.stringify(redactSensitive(value ?? {}), null, 2);
}

function tryPrettyJson(raw: string): string | null {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return null;
  }
}

function tryParseJsonObj(value: unknown): unknown {
  if (typeof value !== "string") return value;
  try {
    return JSON.parse(value);
  } catch {
    return value;
  }
}

function PromptBlocks({ data }: { data: Record<string, unknown> }) {
  const systemText = typeof data.system === "string" ? data.system : null;
  const userObj = data.user !== undefined ? redactSensitive(tryParseJsonObj(data.user)) : null;
  const hasModelMeta = data.model !== undefined || data.temperature !== undefined || data.response_format !== undefined;

  return (
    <div className="flex flex-col gap-3">
      {hasModelMeta && (
        <div className="flex flex-wrap gap-2 text-[11px]">
          {data.model !== undefined && (
            <span className="px-2 py-0.5 rounded font-mono-code" style={{ backgroundColor: "var(--surface-2)", color: "var(--text)" }}>
              model: {String(data.model)}
            </span>
          )}
          {data.temperature !== undefined && (
            <span className="px-2 py-0.5 rounded font-mono-code" style={{ backgroundColor: "var(--surface-2)", color: "var(--muted)" }}>
              temp: {String(data.temperature)}
            </span>
          )}
          {data.response_format !== undefined && (
            <span className="px-2 py-0.5 rounded font-mono-code" style={{ backgroundColor: "var(--surface-2)", color: "var(--muted)" }}>
              format: {String(data.response_format)}
            </span>
          )}
        </div>
      )}

      {systemText !== null && (
        <div className="rounded-lg border overflow-hidden" style={{ borderColor: "var(--border)" }}>
          <div
            className="px-3 py-1.5 flex items-center justify-between gap-2 border-b text-[11px] font-bold uppercase tracking-wide"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-2)", color: "var(--muted)" }}
          >
            <span>System</span>
            <CopyButton text={systemText} />
          </div>
          <pre
            className="m-0 p-3 text-xs leading-relaxed whitespace-pre-wrap break-words font-sans"
            style={{ backgroundColor: "var(--surface)", color: "var(--text)" }}
          >
            {systemText}
          </pre>
        </div>
      )}

      {userObj !== null && (
        <div className="rounded-lg border overflow-hidden" style={{ borderColor: "var(--border)" }}>
          <div
            className="px-3 py-1.5 flex items-center justify-between gap-2 border-b text-[11px] font-bold uppercase tracking-wide"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-2)", color: "var(--muted)" }}
          >
            <span>User</span>
            <CopyButton text={formatBlock(userObj)} />
          </div>
          <pre className="json-box font-mono-code !rounded-none !border-0">
            {formatBlock(userObj)}
          </pre>
        </div>
      )}
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    } catch {
      // ignore clipboard errors
    }
  };
  return (
    <button
      type="button"
      className="btn btn-secondary !min-h-[28px] !px-2 text-xs"
      onClick={handleCopy}
    >
      {copied ? <Check size={12} /> : <Copy size={12} />}
      {copied ? "Đã chép" : "Chép"}
    </button>
  );
}

interface TreeNode {
  span: SpanRecord;
  depth: number;
}

function flattenSpanTree(spans: SpanRecord[]): TreeNode[] {
  const byParent = new Map<string | null, SpanRecord[]>();
  const ids = new Set(spans.map((s) => s.span_id));
  for (const s of spans) {
    const key = s.parent_span_id && ids.has(s.parent_span_id) ? s.parent_span_id : null;
    const list = byParent.get(key) ?? [];
    list.push(s);
    byParent.set(key, list);
  }
  const out: TreeNode[] = [];
  const walk = (parentId: string | null, depth: number) => {
    for (const s of byParent.get(parentId) ?? []) {
      out.push({ span: s, depth });
      walk(s.span_id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

export function LangSmithTraceView({
  spans,
  totalDurationMs,
}: {
  spans: SpanRecord[];
  totalDurationMs: number | null;
}) {
  const tree = useMemo(() => flattenSpanTree(spans), [spans]);
  const [selectedId, setSelectedId] = useState<string>(() => tree[0]?.span.span_id ?? "");
  const [tab, setTab] = useState<"run" | "meta">("run");
  const [outputView, setOutputView] = useState<"pretty" | "raw">("pretty");

  const active = tree.find((n) => n.span.span_id === selectedId)?.span ?? tree[0]?.span ?? null;
  const maxMs = Math.max(
    1,
    totalDurationMs ?? 0,
    ...spans.map((s) => (s.offset_ms ?? 0) + (s.duration_ms ?? 0))
  );

  if (!active) {
    return (
      <div className="card p-6 text-center text-sm" style={{ color: "var(--muted)" }}>
        Chưa có span nào.
      </div>
    );
  }

  const activeInvalid = isInvalidValidateSpan(active);
  const activeValidateErr = validateErrorText(active);
  const rawModelText = active.model_output ?? (active.step_type === "inference" && typeof active.output === "string" ? active.output : null);
  const prettyModelText = rawModelText !== null ? tryPrettyJson(rawModelText) : null;
  const displayedModelText =
    outputView === "pretty" && prettyModelText !== null ? prettyModelText : rawModelText;
  const structuredPrompt =
    (active.step_type === "inference" || active.step_type === "build_prompt") &&
    active.step_type === "inference"
      ? active.input && typeof active.input === "object" && !Array.isArray(active.input)
        ? (active.input as Record<string, unknown>)
        : null
      : active.step_type === "build_prompt" &&
          active.output &&
          typeof active.output === "object" &&
          !Array.isArray(active.output)
        ? (active.output as Record<string, unknown>)
        : null;

  return (
    <div className="card overflow-hidden grid grid-cols-1 lg:grid-cols-12 min-h-[460px]">
      {/* Cột trái: cây span + waterfall */}
      <aside
        className="lg:col-span-5 border-b lg:border-b-0 lg:border-r flex flex-col"
        style={{ borderColor: "var(--border)" }}
      >
        <div
          className="px-4 py-2.5 border-b flex items-center justify-between text-xs font-semibold"
          style={{ borderColor: "var(--border)", color: "var(--muted)", backgroundColor: "var(--surface-2)" }}
        >
          <span>Span tree ({tree.length})</span>
          <span className="font-mono-code">{fmtMs(totalDurationMs ?? maxMs)}</span>
        </div>

        <div className="flex-1 overflow-y-auto max-h-[600px] divide-y" style={{ borderColor: "var(--border)" }}>
          {tree.map(({ span, depth }) => {
            const meta = STEP_STYLE[span.step_type];
            const isInvalid = isInvalidValidateSpan(span);
            const isBlocked = span.step_type === "guardrail" && span.metadata?.blocked === true;
            const isModified = span.step_type === "guardrail" && span.metadata?.modified === true && !isBlocked;
            const isSelected = span.span_id === active.span_id;
            const offsetPct = Math.min(96, Math.max(0, ((span.offset_ms ?? 0) / maxMs) * 100));
            const widthPct = Math.max(2, Math.min(100 - offsetPct, ((span.duration_ms ?? 0) / maxMs) * 100));
            const title = span.label ?? (span.tool_name ? `tool: ${span.tool_name}` : meta.fallback);
            const accentColor = isInvalid || isBlocked ? "var(--error)" : isModified ? "var(--warn)" : meta.color;
            const barColor =
              isInvalid || isBlocked || span.status === "failed"
                ? "var(--error)"
                : isModified || span.status === "timeout"
                  ? "var(--warn)"
                  : meta.bar;

            return (
              <button
                key={span.span_id}
                type="button"
                onClick={() => setSelectedId(span.span_id)}
                className="w-full px-3 py-2.5 text-left flex flex-col gap-1.5 cursor-pointer transition-colors"
                style={{
                  border: "none",
                  borderLeft: isSelected
                    ? `3px solid ${isInvalid ? "var(--error)" : "var(--primary)"}`
                    : "3px solid transparent",
                  backgroundColor: isSelected
                    ? isInvalid
                      ? "var(--error-soft)"
                      : "var(--primary-soft)"
                    : "transparent",
                  paddingLeft: `${12 + depth * 18}px`,
                  color: "var(--text)",
                }}
              >
                <div className="flex items-center justify-between gap-2 min-w-0">
                  <div className="flex items-center gap-1.5 min-w-0">
                    {statusDot(span.status, isInvalid)}
                    <span className="shrink-0" style={{ color: accentColor }}>{meta.icon}</span>
                    <span
                      className="font-mono-code text-xs font-semibold truncate"
                      style={isInvalid ? { color: "var(--error)" } : undefined}
                      title={title}
                    >
                      {title}
                    </span>
                  </div>
                  <span className="font-mono-code text-[11px] shrink-0" style={{ color: "var(--muted)" }}>
                    {fmtMs(span.duration_ms)}
                  </span>
                </div>

                {/* Thanh waterfall theo thời gian */}
                <div className="flex items-center gap-2">
                  <div
                    className="relative flex-1 h-1.5 rounded-full overflow-hidden"
                    style={{ backgroundColor: "var(--surface-2)" }}
                  >
                    <div
                      className="absolute top-0 bottom-0 rounded-full"
                      style={{
                        left: `${offsetPct}%`,
                        width: `${widthPct}%`,
                        backgroundColor: barColor,
                      }}
                    />
                  </div>
                  {span.step_type === "inference" && span.output_tokens !== null && span.output_tokens !== undefined && (
                    <span className="font-mono-code text-[10px] shrink-0" style={{ color: "var(--muted)" }}>
                      {span.input_tokens ?? "?"}/{span.output_tokens} tok
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </aside>

      {/* Cột phải: Inspector chi tiết span */}
      <div className="lg:col-span-7 flex flex-col min-w-0">
        <div
          className="px-4 py-2.5 border-b flex flex-wrap items-center justify-between gap-2"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-2)" }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <span style={{ color: activeInvalid ? "var(--error)" : STEP_STYLE[active.step_type].color }}>
              {STEP_STYLE[active.step_type].icon}
            </span>
            <span
              className="font-mono-code text-xs font-bold truncate"
              style={activeInvalid ? { color: "var(--error)" } : undefined}
            >
              {active.label ?? (active.tool_name ? `tool: ${active.tool_name}` : STEP_STYLE[active.step_type].fallback)}
            </span>
            {activeInvalid ? (
              <span
                className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap"
                style={{ color: "var(--error)", backgroundColor: "var(--error-soft)" }}
              >
                <XCircle size={13} />
                Không hợp lệ
              </span>
            ) : (
              <StatusBadge status={active.status} />
            )}
            <ActionStatusBadge status={active.action_status} />
          </div>

          <div className="inline-flex rounded-md p-0.5" style={{ backgroundColor: "var(--surface)" }}>
            <button
              type="button"
              className="px-2.5 min-h-[28px] rounded text-xs font-semibold cursor-pointer"
              style={{
                border: "none",
                backgroundColor: tab === "run" ? "var(--primary-soft)" : "transparent",
                color: tab === "run" ? "var(--primary)" : "var(--muted)",
              }}
              onClick={() => setTab("run")}
            >
              Run
            </button>
            <button
              type="button"
              className="px-2.5 min-h-[28px] rounded text-xs font-semibold cursor-pointer"
              style={{
                border: "none",
                backgroundColor: tab === "meta" ? "var(--primary-soft)" : "transparent",
                color: tab === "meta" ? "var(--primary)" : "var(--muted)",
              }}
              onClick={() => setTab("meta")}
            >
              Metadata
            </button>
          </div>
        </div>

        <div className="p-4 flex-1 overflow-y-auto max-h-[600px] flex flex-col gap-4">
          {active.error && (
            <div
              className="p-3 rounded-lg text-xs"
              style={{ backgroundColor: "var(--error-soft)", color: "var(--error)" }}
            >
              <strong className="font-mono-code">{active.error.code}</strong>: {active.error.message}
            </div>
          )}

          {!active.error && activeValidateErr && (
            <div
              className="p-3 rounded-lg text-xs border"
              style={{
                backgroundColor: "var(--error-soft)",
                color: "var(--error)",
                borderColor: "var(--error)",
              }}
            >
              <strong>Output không hợp lệ:</strong> {activeValidateErr}
            </div>
          )}

          {tab === "run" ? (
            <>
              {/* Chip token & tốc độ cho inference */}
              {active.step_type === "inference" && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Input tok</div>
                    <div className="font-mono-code font-bold mt-0.5">{fmtNull(active.input_tokens)}</div>
                  </div>
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Output tok</div>
                    <div className="font-mono-code font-bold mt-0.5">{fmtNull(active.output_tokens)}</div>
                  </div>
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Tốc độ</div>
                    <div className="font-mono-code font-bold mt-0.5">
                      {active.tokens_per_second !== null && active.tokens_per_second !== undefined
                        ? `${active.tokens_per_second.toFixed(1)} tok/s`
                        : "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Thời lượng</div>
                    <div className="font-mono-code font-bold mt-0.5">{fmtMs(active.duration_ms)}</div>
                  </div>
                </div>
              )}

              {/* Raw model output nổi bật (hỗ trợ Pretty / Raw) */}
              {rawModelText !== null && displayedModelText !== null && (
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                    <span className="text-xs font-bold" style={{ color: "var(--text)" }}>
                      Model output
                    </span>
                    <div className="flex items-center gap-1.5">
                      {prettyModelText !== null && (
                        <div className="inline-flex rounded p-0.5" style={{ backgroundColor: "var(--surface-2)" }}>
                          <button
                            type="button"
                            className="px-2 min-h-[24px] rounded text-[11px] font-semibold cursor-pointer"
                            style={{
                              border: "none",
                              backgroundColor: outputView === "pretty" ? "var(--surface)" : "transparent",
                              color: outputView === "pretty" ? "var(--text)" : "var(--muted)",
                            }}
                            onClick={() => setOutputView("pretty")}
                          >
                            Pretty
                          </button>
                          <button
                            type="button"
                            className="px-2 min-h-[24px] rounded text-[11px] font-semibold cursor-pointer"
                            style={{
                              border: "none",
                              backgroundColor: outputView === "raw" ? "var(--surface)" : "transparent",
                              color: outputView === "raw" ? "var(--text)" : "var(--muted)",
                            }}
                            onClick={() => setOutputView("raw")}
                          >
                            Raw
                          </button>
                        </div>
                      )}
                      <CopyButton text={displayedModelText} />
                    </div>
                  </div>
                  <pre className="json-box font-mono-code">{displayedModelText}</pre>
                </div>
              )}

              {/* Input của bước (hiển thị System/User dạng block đẹp cho LLM) */}
              {active.step_type === "inference" && structuredPrompt ? (
                <div>
                  <div className="text-xs font-bold mb-1.5" style={{ color: "var(--muted)" }}>
                    Input (Messages)
                  </div>
                  <PromptBlocks data={structuredPrompt} />
                </div>
              ) : (
                active.input !== undefined && (
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-1.5">
                      <span className="text-xs font-bold" style={{ color: "var(--muted)" }}>
                        Input
                      </span>
                      <CopyButton text={formatBlock(active.input)} />
                    </div>
                    <pre className="json-box font-mono-code">{formatBlock(active.input)}</pre>
                  </div>
                )
              )}

              {/* Output của bước (build_prompt hiển thị block đẹp, inference đã hiện ở trên) */}
              {active.step_type === "build_prompt" && structuredPrompt ? (
                <div>
                  <div className="text-xs font-bold mb-1.5" style={{ color: "var(--muted)" }}>
                    Prompt đã dựng
                  </div>
                  <PromptBlocks data={structuredPrompt} />
                </div>
              ) : (
                active.step_type !== "inference" && active.output !== undefined && (
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-1.5">
                      <span className="text-xs font-bold" style={{ color: "var(--muted)" }}>
                        Output
                      </span>
                      <CopyButton text={formatBlock(active.output)} />
                    </div>
                    <pre
                      className="json-box font-mono-code"
                      style={activeInvalid ? { borderColor: "var(--error)" } : undefined}
                    >
                      {formatBlock(active.output)}
                    </pre>
                  </div>
                )
              )}

              {/* Tool arguments / receipt / state diff */}
              {active.step_type === "tool" && (
                <StateDiff before={active.state_before} after={active.state_after} />
              )}
            </>
          ) : (
            <div className="flex flex-col gap-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                  <div style={{ color: "var(--muted)" }}>span_id</div>
                  <div className="font-mono-code font-semibold mt-0.5 break-all">{active.span_id}</div>
                </div>
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                  <div style={{ color: "var(--muted)" }}>parent_span_id</div>
                  <div className="font-mono-code font-semibold mt-0.5 break-all">{fmtNull(active.parent_span_id)}</div>
                </div>
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                  <div style={{ color: "var(--muted)" }}>Bắt đầu (VN)</div>
                  <div className="font-mono-code font-semibold mt-0.5">{fmtVietnamTime(active.started_at)}</div>
                </div>
                <div className="p-2.5 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                  <div style={{ color: "var(--muted)" }}>Offset / Duration</div>
                  <div className="font-mono-code font-semibold mt-0.5">
                    +{fmtMs(active.offset_ms ?? 0)} / {fmtMs(active.duration_ms)}
                  </div>
                </div>
              </div>
              {active.metadata && (
                <div>
                  <div className="text-xs font-bold mb-1.5" style={{ color: "var(--muted)" }}>
                    Thông số bước
                  </div>
                  <pre className="json-box font-mono-code">{JSON.stringify(active.metadata, null, 2)}</pre>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
