import { useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Cpu,
  FileCheck,
  MessageSquare,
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
  id: string;
  span: SpanRecord | null;
  label: string;
  stepType: StepType;
  status: SpanRecord["status"];
  invalid: boolean;
  offsetMs: number;
  durationMs: number;
  depth: number;
  hasChildren: boolean;
  ancestorHasMore: boolean[];
  isLast: boolean;
  isVirtual: boolean;
  parentId: string | null;
}

function buildWaterfallTree(spans: SpanRecord[], totalDurationMs: number | null): {
  nodes: TreeNode[];
  maxMs: number;
} {
  if (spans.length === 0) return { nodes: [], maxMs: 1 };

  const ids = new Set(spans.map((s) => s.span_id));
  const hasRealHierarchy = spans.some(
    (s) => (s.parent_span_id && ids.has(s.parent_span_id)) || s.step_type === "agent"
  );

  // Tính offset dự phòng nếu span không có offset_ms
  let cursor = 0;
  const resolvedOffsets = new Map<string, number>();
  for (const s of spans) {
    const off = typeof s.offset_ms === "number" && Number.isFinite(s.offset_ms) ? Math.max(0, s.offset_ms) : cursor;
    resolvedOffsets.set(s.span_id, off);
    cursor = Math.max(cursor, off + Math.max(0, s.duration_ms ?? 0));
  }

  const maxMs = Math.max(
    1,
    totalDurationMs ?? 0,
    ...spans.map((s) => (resolvedOffsets.get(s.span_id) ?? 0) + Math.max(0, s.duration_ms ?? 0))
  );

  const byParent = new Map<string | null, SpanRecord[]>();
  for (const s of spans) {
    const key = s.parent_span_id && ids.has(s.parent_span_id) ? s.parent_span_id : null;
    const list = byParent.get(key) ?? [];
    list.push(s);
    byParent.set(key, list);
  }
  for (const list of byParent.values()) {
    list.sort((a, b) => {
      const diff = (resolvedOffsets.get(a.span_id) ?? 0) - (resolvedOffsets.get(b.span_id) ?? 0);
      if (Math.abs(diff) > 0.01) return diff;
      return a.started_at.localeCompare(b.started_at);
    });
  }

  const out: TreeNode[] = [];
  const walk = (parentId: string | null, depth: number, ancestorHasMore: boolean[]) => {
    const siblings = byParent.get(parentId) ?? [];
    siblings.forEach((s, idx) => {
      const isLast = idx === siblings.length - 1;
      const children = byParent.get(s.span_id) ?? [];
      const meta = STEP_STYLE[s.step_type];
      const title = s.label ?? (s.tool_name ? `tool: ${s.tool_name}` : meta.fallback);
      out.push({
        id: s.span_id,
        span: s,
        label: title,
        stepType: s.step_type,
        status: s.status,
        invalid: isInvalidValidateSpan(s),
        offsetMs: resolvedOffsets.get(s.span_id) ?? 0,
        durationMs: Math.max(0, s.duration_ms ?? 0),
        depth,
        hasChildren: children.length > 0,
        ancestorHasMore,
        isLast,
        isVirtual: false,
        parentId,
      });
      if (children.length > 0) {
        walk(s.span_id, depth + 1, depth === 0 ? [] : [...ancestorHasMore, !isLast]);
      }
    });
  };

  if (hasRealHierarchy) {
    walk(null, 0, []);
    return { nodes: out, maxMs };
  }

  // Span phẳng từ backend: bọc bằng nút gốc ảo agent_run để hiển thị dạng cây thác kiểu LangSmith
  const hasFail = spans.some((s) => s.status === "failed");
  const hasTimeout = spans.some((s) => s.status === "timeout");
  const rootStatus: SpanRecord["status"] = hasFail ? "failed" : hasTimeout ? "timeout" : "success";
  const virtualRootId = "__virtual_agent_root__";
  out.push({
    id: virtualRootId,
    span: null,
    label: "agent_run",
    stepType: "agent",
    status: rootStatus,
    invalid: false,
    offsetMs: 0,
    durationMs: maxMs,
    depth: 0,
    hasChildren: spans.length > 0,
    ancestorHasMore: [],
    isLast: true,
    isVirtual: true,
    parentId: null,
  });

  const flat = byParent.get(null) ?? [];
  flat.forEach((s, idx) => {
    const isLast = idx === flat.length - 1;
    const meta = STEP_STYLE[s.step_type];
    const title = s.label ?? (s.tool_name ? `tool: ${s.tool_name}` : meta.fallback);
    out.push({
      id: s.span_id,
      span: s,
      label: title,
      stepType: s.step_type,
      status: s.status,
      invalid: isInvalidValidateSpan(s),
      offsetMs: resolvedOffsets.get(s.span_id) ?? 0,
      durationMs: Math.max(0, s.duration_ms ?? 0),
      depth: 1,
      hasChildren: false,
      ancestorHasMore: [],
      isLast,
      isVirtual: false,
      parentId: virtualRootId,
    });
  });

  return { nodes: out, maxMs };
}

export function LangSmithTraceView({
  spans,
  totalDurationMs,
}: {
  spans: SpanRecord[];
  totalDurationMs: number | null;
}) {
  const { nodes: tree, maxMs } = useMemo(
    () => buildWaterfallTree(spans, totalDurationMs),
    [spans, totalDurationMs]
  );
  const firstRealId = tree.find((n) => n.span !== null)?.id ?? "";
  const [selectedId, setSelectedId] = useState<string>(firstRealId);
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set());
  const [tab, setTab] = useState<"run" | "meta">("run");
  const [outputView, setOutputView] = useState<"pretty" | "raw">("pretty");

  const visibleTree = useMemo(() => {
    const hidden = new Set<string>();
    const out: TreeNode[] = [];
    for (const node of tree) {
      if (node.parentId && (collapsedIds.has(node.parentId) || hidden.has(node.parentId))) {
        hidden.add(node.id);
        continue;
      }
      out.push(node);
    }
    return out;
  }, [tree, collapsedIds]);

  const toggleCollapse = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setCollapsedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const active =
    tree.find((n) => n.id === selectedId && n.span !== null)?.span ??
    tree.find((n) => n.span !== null)?.span ??
    null;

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

  const realCount = tree.filter((n) => !n.isVirtual).length;

  return (
    <div className="card overflow-hidden grid grid-cols-1 lg:grid-cols-12 min-h-[460px]">
      {/* Cột trái: cây span dạng thác (waterfall) kiểu LangSmith */}
      <aside
        className="lg:col-span-6 border-b lg:border-b-0 lg:border-r flex flex-col min-w-0"
        style={{ borderColor: "var(--border)" }}
      >
        {/* Header cột trace */}
        <div
          className="px-3 py-2 border-b text-[11px] font-semibold flex items-center justify-between"
          style={{ borderColor: "var(--border)", color: "var(--muted)", backgroundColor: "var(--surface-2)" }}
        >
          <span className="truncate">Trace ({realCount})</span>
          <span className="font-mono-code tabular-nums">{fmtMs(totalDurationMs ?? maxMs)}</span>
        </div>

        <div className="flex-1 overflow-y-auto max-h-[600px]">
          {visibleTree.map((node) => {
            const meta = STEP_STYLE[node.stepType];
            const isSelected = node.span !== null && node.span.span_id === active.span_id;
            const isCollapsed = collapsedIds.has(node.id);
            const offsetPct = Math.min(98, Math.max(0, (node.offsetMs / maxMs) * 100));
            const rawWidthPct = (node.durationMs / maxMs) * 100;
            const widthPct = Math.max(node.durationMs > 0 ? 1.5 : 0.8, Math.min(100 - offsetPct, rawWidthPct));
            const accentColor = node.invalid ? "var(--error)" : meta.color;
            const barColor =
              node.invalid || node.status === "failed"
                ? "var(--error)"
                : node.status === "timeout"
                  ? "var(--warn)"
                  : meta.bar;
            const showLabelInside = widthPct >= 34;
            const showLabelLeft = !showLabelInside && offsetPct + widthPct > 72;
            const tooltip = `${node.label} · +${fmtMs(node.offsetMs)} → +${fmtMs(node.offsetMs + node.durationMs)} (${fmtMs(node.durationMs)})`;
            const span = node.span;

            return (
              <div
                key={node.id}
                role={node.isVirtual ? undefined : "button"}
                tabIndex={node.isVirtual ? undefined : 0}
                onClick={() => {
                  if (node.isVirtual) {
                    setCollapsedIds((prev) => {
                      const next = new Set(prev);
                      if (next.has(node.id)) next.delete(node.id);
                      else next.add(node.id);
                      return next;
                    });
                    return;
                  }
                  if (span) setSelectedId(span.span_id);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    if (span) setSelectedId(span.span_id);
                  }
                }}
                title={tooltip}
                className="grid grid-cols-[minmax(0,1.05fr)_minmax(140px,1fr)] items-stretch border-b cursor-pointer transition-colors"
                style={{
                  borderColor: "var(--border)",
                  borderLeft: isSelected
                    ? `3px solid ${node.invalid ? "var(--error)" : "var(--primary)"}`
                    : "3px solid transparent",
                  backgroundColor: isSelected
                    ? node.invalid
                      ? "var(--error-soft)"
                      : "var(--primary-soft)"
                    : node.isVirtual
                      ? "color-mix(in srgb, var(--surface-2) 45%, transparent)"
                      : "transparent",
                  color: "var(--text)",
                }}
              >
                {/* Cột tên + đường nối cây phân cấp */}
                <div className="flex items-center min-w-0 pr-2 py-2 pl-2">
                  {/* Đường dọc cho các cấp cha còn sibling bên dưới */}
                  {node.ancestorHasMore.map((hasMore, i) => (
                    <span
                      key={i}
                      className="relative shrink-0 self-stretch"
                      style={{ width: "16px" }}
                      aria-hidden="true"
                    >
                      {hasMore && (
                        <span
                          className="absolute top-0 bottom-0 left-[7px] w-px"
                          style={{ backgroundColor: "var(--border)" }}
                        />
                      )}
                    </span>
                  ))}

                  {/* Nhánh nối ├─ hoặc └─ */}
                  {node.depth > 0 && (
                    <span
                      className="relative shrink-0 self-stretch -my-2"
                      style={{ width: "16px" }}
                      aria-hidden="true"
                    >
                      <span
                        className="absolute top-0 left-[7px] w-px"
                        style={{
                          bottom: node.isLast ? "50%" : "0",
                          backgroundColor: "var(--border)",
                        }}
                      />
                      <span
                        className="absolute top-1/2 left-[7px] right-0 h-px"
                        style={{ backgroundColor: "var(--border)" }}
                      />
                    </span>
                  )}

                  {/* Nút thu/mở nhánh */}
                  {node.hasChildren ? (
                    <button
                      type="button"
                      aria-label={isCollapsed ? "Mở rộng" : "Thu gọn"}
                      onClick={(e) => toggleCollapse(node.id, e)}
                      className="shrink-0 w-4 h-4 mr-1 inline-flex items-center justify-center rounded hover:opacity-80 cursor-pointer"
                      style={{ border: "none", background: "transparent", color: "var(--muted)", padding: 0 }}
                    >
                      {isCollapsed ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                    </button>
                  ) : (
                    <span className="shrink-0 w-2" aria-hidden="true" />
                  )}

                  <span className="shrink-0 mr-1.5">{statusDot(node.status, node.invalid)}</span>
                  <span className="shrink-0 mr-1.5" style={{ color: accentColor }}>{meta.icon}</span>
                  <div className="min-w-0 flex flex-col">
                    <span
                      className="font-mono-code text-xs font-semibold truncate"
                      style={node.invalid ? { color: "var(--error)" } : undefined}
                    >
                      {node.label}
                    </span>
                    {span?.step_type === "inference" && span.output_tokens !== null && span.output_tokens !== undefined && (
                      <span className="font-mono-code text-[10px] leading-tight" style={{ color: "var(--muted)" }}>
                        {span.input_tokens ?? "?"} → {span.output_tokens} tok
                      </span>
                    )}
                  </div>
                </div>

                {/* Cột biểu đồ thác (waterfall timeline) */}
                <div className="relative px-2 py-2 flex items-center">
                  <div className="relative w-full h-4 flex items-center">
                    <div
                      className="absolute top-0.5 bottom-0.5 rounded-[3px] flex items-center"
                      style={{
                        left: `${offsetPct}%`,
                        width: `${widthPct}%`,
                        minWidth: "4px",
                        backgroundColor: node.isVirtual ? "var(--primary)" : barColor,
                        opacity: node.isVirtual ? 0.35 : 0.92,
                      }}
                    >
                      {showLabelInside && (
                        <span
                          className="px-1.5 text-[10px] font-bold font-mono-code tabular-nums whitespace-nowrap truncate"
                          style={{ color: node.isVirtual ? "var(--text)" : "#fff" }}
                        >
                          {fmtMs(node.durationMs)}
                        </span>
                      )}
                    </div>

                    {!showLabelInside && (
                      <span
                        className="absolute text-[10px] font-semibold font-mono-code tabular-nums whitespace-nowrap pointer-events-none"
                        style={{
                          color: "var(--muted)",
                          ...(showLabelLeft
                            ? { right: `${100 - offsetPct + 1.5}%` }
                            : { left: `${Math.min(offsetPct + widthPct + 1.5, 96)}%` }),
                        }}
                      >
                        {fmtMs(node.durationMs)}
                      </span>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </aside>

      {/* Cột phải: Inspector chi tiết span */}
      <div className="lg:col-span-6 flex flex-col min-w-0">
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
