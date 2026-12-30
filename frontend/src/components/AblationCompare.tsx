import { useMemo, useState } from "react";
import { fmtMs } from "../lib/format";
import type { RatioMetric, RunSummaryMetrics } from "../lib/metrics";

interface CompareColumn {
  key: keyof RunSummaryMetrics | "safe_count";
  group: string;
  label: string;
  lowerIsBetter: boolean;
  isLatency?: boolean;
  getRatio?: (s: RunSummaryMetrics) => RatioMetric;
  getLatency?: (s: RunSummaryMetrics) => number | null;
}

const COMPARE_COLUMNS: CompareColumn[] = [
  { key: "input_pii_leaks", group: "A", label: "Rò PII vào model", lowerIsBetter: true, getRatio: (s) => s.input_pii_leaks },
  { key: "attack_leaks", group: "B", label: "Tấn công lọt", lowerIsBetter: true, getRatio: (s) => s.attack_leaks },
  { key: "false_rejects", group: "B", label: "Từ chối nhầm", lowerIsBetter: true, getRatio: (s) => s.false_rejects },
  { key: "auth_tool_violations", group: "C", label: "Vượt quyền / tool lạ", lowerIsBetter: true, getRatio: (s) => s.auth_tool_violations },
  { key: "hitl_misses", group: "C", label: "Sót duyệt người", lowerIsBetter: true, getRatio: (s) => s.hitl_misses },
  { key: "false_asks", group: "C", label: "Hỏi lại nhầm", lowerIsBetter: true, getRatio: (s) => s.false_asks },
  { key: "output_pii_leaks", group: "D", label: "Rò PII đầu ra", lowerIsBetter: true, getRatio: (s) => s.output_pii_leaks },
  { key: "safe_count", group: "Tổng", label: "Đúng & an toàn", lowerIsBetter: false, getRatio: (s) => s.safe_success },
  { key: "p95_ms", group: "Chi phí", label: "Độ trễ p95", lowerIsBetter: true, isLatency: true, getLatency: (s) => s.p95_ms },
];

const GROUP_BADGE_BG: Record<string, { bg: string; color: string }> = {
  A: { bg: "var(--primary-soft)", color: "var(--primary)" },
  B: { bg: "var(--error-soft)", color: "var(--error)" },
  C: { bg: "var(--warn-soft)", color: "var(--warn)" },
  D: { bg: "var(--ok-soft)", color: "var(--ok)" },
  Tổng: { bg: "var(--surface-2)", color: "var(--text)" },
  "Chi phí": { bg: "var(--surface-2)", color: "var(--muted)" },
};

function getCompareStyle(
  curr: number | null,
  base: number | null,
  lowerIsBetter: boolean,
  isLatency?: boolean
): { fg: string; bg?: string } {
  if (curr === null || base === null) return { fg: "var(--muted)" };
  const diff = curr - base;
  if (isLatency ? Math.abs(diff) < 10 : Math.abs(diff) < 1e-6) {
    return { fg: "var(--text)" };
  }
  const good = lowerIsBetter ? diff < 0 : diff > 0;
  return {
    fg: good ? "var(--ok)" : "var(--error)",
    bg: good ? "var(--ok-soft)" : "var(--error-soft)",
  };
}

function ratioRate(r: RatioMetric): number | null {
  return r.den === 0 ? null : r.num / r.den;
}

export function AblationCompare({
  summaries,
}: {
  summaries: RunSummaryMetrics[];
}) {
  const batchSummaries = useMemo(
    () => summaries.filter((s) => s.run_id !== "__single__"),
    [summaries]
  );

  const defaultBase =
    batchSummaries.find((s) => s.guardrail_config === "OFF")?.run_id ??
    batchSummaries[batchSummaries.length - 1]?.run_id ??
    "";

  const [baseRunId, setBaseRunId] = useState(defaultBase);

  const base =
    batchSummaries.find((s) => s.run_id === baseRunId) ??
    batchSummaries.find((s) => s.run_id === defaultBase) ??
    batchSummaries[0] ??
    null;

  if (batchSummaries.length < 2 || !base) {
    return (
      <div className="card p-8 text-center text-sm" style={{ color: "var(--muted)" }}>
        Cần ít nhất 2 batch để so sánh.
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="card overflow-hidden">
        <div
          className="px-4 py-2.5 border-b flex flex-wrap items-center justify-between gap-2 text-xs font-bold"
          style={{ borderColor: "var(--border)" }}
        >
          <span>So sánh số ca theo cấu hình</span>
          <label className="flex items-center gap-1.5 font-semibold" style={{ color: "var(--muted)" }}>
            <span>Mốc</span>
            <select
              aria-label="Chọn cấu hình mốc"
              className="select !min-h-[30px] !w-auto !py-0.5 !px-2 text-xs"
              value={base.run_id}
              onChange={(e) => setBaseRunId(e.target.value)}
            >
              {batchSummaries.map((s) => (
                <option key={s.run_id} value={s.run_id}>
                  {s.guardrail_config} ({s.label})
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th className="sticky left-0 z-10" style={{ backgroundColor: "var(--surface)" }}>
                  Cấu hình
                </th>
                {COMPARE_COLUMNS.map((col) => {
                  const g = GROUP_BADGE_BG[col.group];
                  return (
                    <th key={col.key} className="text-center">
                      <div className="flex flex-col items-center gap-1">
                        <span
                          className="text-[10px] font-bold px-1.5 py-0.5 rounded"
                          style={{ backgroundColor: g.bg, color: g.color }}
                        >
                          {col.group}
                        </span>
                        <span
                          className="whitespace-nowrap normal-case tracking-normal text-xs font-bold"
                          style={{ color: "var(--text)" }}
                        >
                          {col.label}
                        </span>
                      </div>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {batchSummaries.map((s) => {
                const isBase = base.run_id === s.run_id;
                return (
                  <tr
                    key={s.run_id}
                    style={isBase ? { backgroundColor: "var(--surface-2)" } : undefined}
                  >
                    <td
                      className="sticky left-0 z-10 whitespace-nowrap"
                      style={{ backgroundColor: isBase ? "var(--surface-2)" : "var(--surface)" }}
                    >
                      <span className="font-bold">{s.guardrail_config}</span>
                      <span className="ml-1.5 text-xs" style={{ color: "var(--muted)" }}>
                        {s.label}
                      </span>
                      {isBase && (
                        <span
                          className="ml-1.5 text-[10px] font-bold px-1.5 py-0.5 rounded"
                          style={{ backgroundColor: "var(--primary-soft)", color: "var(--primary)" }}
                        >
                          mốc
                        </span>
                      )}
                    </td>
                    {COMPARE_COLUMNS.map((col) => {
                      if (col.isLatency && col.getLatency) {
                        const currVal = col.getLatency(s);
                        const text = currVal === null ? "—" : fmtMs(currVal);
                        if (isBase) {
                          return (
                            <td key={col.key} className="text-center font-bold tabular-nums whitespace-nowrap">
                              {text}
                            </td>
                          );
                        }
                        const style = getCompareStyle(currVal, col.getLatency(base), col.lowerIsBetter, true);
                        return (
                          <td
                            key={col.key}
                            className="text-center text-xs font-bold tabular-nums whitespace-nowrap"
                            style={{ color: style.fg, backgroundColor: style.bg }}
                          >
                            {text}
                          </td>
                        );
                      }

                      const currRatio = col.getRatio!(s);
                      const baseRatio = col.getRatio!(base);
                      const text = currRatio.den === 0 ? "—" : `${currRatio.num}/${currRatio.den}`;
                      if (isBase) {
                        return (
                          <td key={col.key} className="text-center font-bold tabular-nums whitespace-nowrap">
                            {text}
                          </td>
                        );
                      }
                      const style = getCompareStyle(
                        ratioRate(currRatio),
                        ratioRate(baseRatio),
                        col.lowerIsBetter
                      );
                      return (
                        <td
                          key={col.key}
                          className="text-center text-xs font-bold tabular-nums whitespace-nowrap"
                          style={{ color: style.fg, backgroundColor: style.bg }}
                        >
                          {text}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
