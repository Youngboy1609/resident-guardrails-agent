import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Clock,
  Cpu,
  Database,
  HardDrive,
  ListChecks,
  RefreshCw,
  Server,
} from "lucide-react";
import { getHealth, getMetrics, getModelHealth, getTraces } from "../api/client";
import { fmtMs, fmtNull, fmtPct, fmtVietnamTime } from "../lib/format";
import { DecisionBadge, EvalBadge, HealthBadge, StatusBadge } from "../components/Badges";
import { MetricCard } from "../components/MetricCard";

export function OverviewPage() {
  const qc = useQueryClient();

  const healthQ = useQuery({
    queryKey: ["health"],
    queryFn: getHealth,
    refetchInterval: 10_000,
  });
  const modelHealthQ = useQuery({
    queryKey: ["model-health"],
    queryFn: getModelHealth,
    refetchInterval: 10_000,
  });
  const metricsQ = useQuery({
    queryKey: ["metrics"],
    queryFn: getMetrics,
    refetchInterval: 10_000,
  });
  const recentQ = useQuery({
    queryKey: ["traces", "recent"],
    queryFn: () => getTraces({ page: 1, page_size: 5 }),
    refetchInterval: 10_000,
  });

  const isDown = healthQ.isError;
  const lastUpdated = healthQ.data?.checked_at ?? null;
  const modelState =
    modelHealthQ.data && modelHealthQ.data !== "unknown"
      ? modelHealthQ.data
      : isDown
        ? "unknown"
        : (healthQ.data?.model ?? "unknown");
  const currentModelName =
    healthQ.data?.model_name ??
    recentQ.data?.items.find((item) => item.model_name)?.model_name ??
    "Model";
  const [lastRefreshedMs, setLastRefreshedMs] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const t = Math.max(
      healthQ.dataUpdatedAt,
      healthQ.errorUpdatedAt,
      modelHealthQ.dataUpdatedAt,
      metricsQ.dataUpdatedAt,
      metricsQ.errorUpdatedAt,
      recentQ.dataUpdatedAt
    );
    if (t > 0) setLastRefreshedMs(t);
  }, [
    healthQ.dataUpdatedAt,
    healthQ.errorUpdatedAt,
    modelHealthQ.dataUpdatedAt,
    metricsQ.dataUpdatedAt,
    metricsQ.errorUpdatedAt,
    recentQ.dataUpdatedAt,
  ]);

  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 1_000);
    return () => window.clearInterval(id);
  }, []);

  const elapsedSec = lastRefreshedMs !== null ? Math.max(0, Math.floor((nowMs - lastRefreshedMs) / 1000)) : null;

  const refreshAll = () => {
    setLastRefreshedMs(Date.now());
    setNowMs(Date.now());
    void qc.invalidateQueries({ queryKey: ["health"] });
    void qc.invalidateQueries({ queryKey: ["model-health"] });
    void qc.invalidateQueries({ queryKey: ["metrics"] });
    void qc.invalidateQueries({ queryKey: ["traces", "recent"] });
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight m-0">Tổng quan</h1>
          <div className="text-xs mt-1" style={{ color: "var(--muted)" }}>
            Cập nhật gần nhất: {fmtVietnamTime(lastUpdated)} · Tự làm mới 10s
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs whitespace-nowrap" style={{ color: "var(--muted)" }}>
            Làm mới lần cuối: {elapsedSec !== null ? `${elapsedSec}s trước` : "—"}
          </span>
          <button type="button" className="btn btn-secondary" onClick={refreshAll}>
            <RefreshCw size={15} className={healthQ.isFetching || metricsQ.isFetching ? "animate-spin" : ""} />
            Làm mới
          </button>
        </div>
      </div>

      {/* Trạng thái hệ thống */}
      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4" aria-label="Trạng thái dịch vụ">
        <div className="card p-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-sm font-semibold min-w-0">
            <Server size={17} className="shrink-0" style={{ color: "var(--primary)" }} />
            <span className="truncate">Server</span>
          </div>
          <HealthBadge state={isDown ? "down" : (healthQ.data?.api ?? "unknown")} />
        </div>
        <div className="card p-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-sm font-semibold min-w-0" title={currentModelName}>
            <Cpu size={17} className="shrink-0" style={{ color: "var(--primary)" }} />
            <span className="truncate font-mono-code text-xs sm:text-sm">{currentModelName}</span>
          </div>
          <HealthBadge state={modelState} />
        </div>
        <div className="card p-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-sm font-semibold min-w-0">
            <Database size={17} className="shrink-0" style={{ color: "var(--primary)" }} />
            <span className="truncate">Database</span>
          </div>
          <HealthBadge state={isDown ? "unknown" : (healthQ.data?.database ?? "unknown")} />
        </div>
      </section>

      {/* Metrics */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-4" aria-label="Chỉ số hệ thống">
        <MetricCard label="CPU" value={fmtPct(metricsQ.data?.cpu_pct)} icon={<Cpu size={15} />} />
        <MetricCard label="RAM" value={fmtPct(metricsQ.data?.ram_pct)} icon={<HardDrive size={15} />} />
        <MetricCard label="GPU" value={fmtPct(metricsQ.data?.gpu_pct)} sub={metricsQ.data?.gpu_pct === null ? "Không có GPU" : undefined} />
        <MetricCard label="VRAM" value={fmtPct(metricsQ.data?.vram_pct)} />
        <MetricCard label="Tổng lượt" value={fmtNull(metricsQ.data?.total ?? 0)} icon={<ListChecks size={15} />} />
        <MetricCard label="Lỗi / Quá hạn" value={`${metricsQ.data?.failed ?? 0} / ${metricsQ.data?.timeout ?? 0}`} icon={<AlertTriangle size={15} />} />
        <MetricCard label="p50 latency" value={fmtMs(metricsQ.data?.p50_ms)} icon={<Clock size={15} />} />
        <MetricCard label="p95 latency" value={fmtMs(metricsQ.data?.p95_ms)} icon={<Clock size={15} />} />
      </section>

      {/* Recent traces */}
      <section className="card overflow-hidden">
        <div className="px-4 py-3 border-b flex items-center justify-between gap-3" style={{ borderColor: "var(--border)" }}>
          <h2 className="text-sm font-bold m-0">Traces gần đây</h2>
          <Link to="/traces" className="text-xs font-semibold no-underline" style={{ color: "var(--primary)" }}>
            Xem tất cả →
          </Link>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Trace</th>
                <th>Case</th>
                <th>Thời điểm (VN)</th>
                <th>Trạng thái</th>
                <th>Quyết định</th>
                <th>Đánh giá</th>
                <th>Thời lượng</th>
              </tr>
            </thead>
            <tbody>
              {recentQ.isLoading ? (
                <tr>
                  <td colSpan={7} className="text-center py-8" style={{ color: "var(--muted)" }}>
                    Đang tải…
                  </td>
                </tr>
              ) : (recentQ.data?.items.length ?? 0) === 0 ? (
                <tr>
                  <td colSpan={7} className="text-center py-8" style={{ color: "var(--muted)" }}>
                    Chưa có trace.
                  </td>
                </tr>
              ) : (
                recentQ.data?.items.map((item) => (
                  <tr key={item.trace_id}>
                    <td>
                      <Link
                        to={`/traces/${encodeURIComponent(item.trace_id)}`}
                        className="font-mono-code font-semibold no-underline"
                        style={{ color: "var(--primary)" }}
                      >
                        {item.trace_id}
                      </Link>
                    </td>
                    <td className="font-mono-code">{fmtNull(item.case_id)}</td>
                    <td className="whitespace-nowrap text-xs" style={{ color: "var(--muted)" }}>
                      {fmtVietnamTime(item.started_at)}
                    </td>
                    <td><StatusBadge status={item.status} /></td>
                    <td><DecisionBadge decision={item.decision} /></td>
                    <td><EvalBadge result={item.evaluation_result} /></td>
                    <td className="font-mono-code whitespace-nowrap">{fmtMs(item.duration_ms)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
