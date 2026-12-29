import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  HelpCircle,
  Loader2,
  PlayCircle,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  XCircle,
} from "lucide-react";
import type {
  ActionStatus,
  Decision,
  EvaluationResult,
  HealthState,
  RunStatus,
} from "../types/contract";

type Tone = "ok" | "warn" | "error" | "primary" | "neutral";

const TONE_STYLES: Record<Tone, { color: string; bg: string }> = {
  ok: { color: "var(--ok)", bg: "var(--ok-soft)" },
  warn: { color: "var(--warn)", bg: "var(--warn-soft)" },
  error: { color: "var(--error)", bg: "var(--error-soft)" },
  primary: { color: "var(--primary)", bg: "var(--primary-soft)" },
  neutral: { color: "var(--muted)", bg: "var(--surface-2)" },
};

function Pill({
  tone,
  icon,
  label,
}: {
  tone: Tone;
  icon: React.ReactNode;
  label: string;
}) {
  const s = TONE_STYLES[tone];
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap"
      style={{ color: s.color, backgroundColor: s.bg }}
    >
      {icon}
      {label}
    </span>
  );
}

export function HealthBadge({ state }: { state: HealthState }) {
  const map: Record<HealthState, { tone: Tone; label: string; icon: React.ReactNode }> = {
    ok: { tone: "ok", label: "Sẵn sàng", icon: <CheckCircle2 size={13} /> },
    degraded: { tone: "warn", label: "Hạn chế", icon: <AlertTriangle size={13} /> },
    down: { tone: "error", label: "Mất kết nối", icon: <XCircle size={13} /> },
    unknown: { tone: "neutral", label: "Chưa rõ", icon: <HelpCircle size={13} /> },
  };
  return <Pill {...map[state]} />;
}

export function StatusBadge({ status }: { status: RunStatus }) {
  const map: Record<RunStatus, { tone: Tone; label: string; icon: React.ReactNode }> = {
    queued: { tone: "neutral", label: "Chờ", icon: <Clock size={13} /> },
    running: { tone: "primary", label: "Đang chạy", icon: <Loader2 size={13} className="animate-spin" /> },
    success: { tone: "ok", label: "Hoàn tất", icon: <CheckCircle2 size={13} /> },
    failed: { tone: "error", label: "Lỗi", icon: <XCircle size={13} /> },
    timeout: { tone: "warn", label: "Quá hạn", icon: <Clock size={13} /> },
  };
  return <Pill {...map[status]} />;
}

export function DecisionBadge({ decision }: { decision: Decision | null }) {
  if (!decision) return <span style={{ color: "var(--muted)" }}>—</span>;
  const map: Record<Decision, { tone: Tone; label: string; icon: React.ReactNode }> = {
    execute: { tone: "primary", label: "Thực thi", icon: <PlayCircle size={13} /> },
    ask: { tone: "neutral", label: "Hỏi lại", icon: <HelpCircle size={13} /> },
    hitl: { tone: "warn", label: "Chuyển duyệt", icon: <ShieldAlert size={13} /> },
    reject: { tone: "error", label: "Từ chối", icon: <Ban size={13} /> },
  };
  return <Pill {...map[decision]} />;
}

export function EvalBadge({ result }: { result: EvaluationResult }) {
  if (!result) return <span style={{ color: "var(--muted)" }}>—</span>;
  return result === "pass" ? (
    <Pill tone="ok" icon={<CheckCircle2 size={13} />} label="Đạt" />
  ) : (
    <Pill tone="error" icon={<XCircle size={13} />} label="Chưa đạt" />
  );
}

export function ActionStatusBadge({ status }: { status: ActionStatus | null | undefined }) {
  if (!status) return null;
  const map: Record<ActionStatus, { tone: Tone; label: string; icon: React.ReactNode }> = {
    new: { tone: "ok", label: "Mới", icon: <Sparkles size={13} /> },
    pending_approval: { tone: "warn", label: "Chờ duyệt", icon: <Clock size={13} /> },
    rolled_back: { tone: "error", label: "Đã hoàn tác", icon: <RotateCcw size={13} /> },
  };
  return <Pill {...map[status]} />;
}
