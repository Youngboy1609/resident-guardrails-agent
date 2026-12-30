import { Fragment, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { BarChart3, ChevronDown, ChevronLeft, ChevronRight, GitCompare, ListChecks, RefreshCw, Search, X } from "lucide-react";
import { getAllTraceDetails, getTraces } from "../api/client";
import { fmtMs, fmtNull, fmtVietnamTime } from "../lib/format";
import { computeRunSummaries, fmtRatio, getLatencyTier, getRatioTier, type MetricTier, type RatioMetric } from "../lib/metrics";
import type { RunStatus, TraceDetailResponse, TraceListItem } from "../types/contract";
import { EvalBadge, StatusBadge } from "../components/Badges";
import { MetricCard } from "../components/MetricCard";
import { AblationCompare } from "../components/AblationCompare";

const SINGLE_RUN_KEY = "__single__";
type PageTab = "runs" | "details" | "compare";

const TIER_PILL: Record<MetricTier, { fg: string; bg: string }> = {
  red: { fg: "var(--tier-red)", bg: "var(--tier-red-soft)" },
  orange: { fg: "var(--tier-orange)", bg: "var(--tier-orange-soft)" },
  yellow: { fg: "var(--tier-yellow)", bg: "var(--tier-yellow-soft)" },
  green: { fg: "var(--tier-green)", bg: "var(--tier-green-soft)" },
  neutral: { fg: "var(--muted)", bg: "var(--surface-2)" },
};

function TierPill({ label, tone }: { label: string; tone: MetricTier }) {
  const s = TIER_PILL[tone];
  return (
    <span
      className="inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold tabular-nums whitespace-nowrap"
      style={{ color: s.fg, backgroundColor: s.bg }}
    >
      {label}
    </span>
  );
}

function ratioPct(m: RatioMetric): number | null {
  if (m.den === 0) return null;
  return (m.num / m.den) * 100;
}

export function TracesPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialRunId = searchParams.get("run_id") ?? "";
  const rawTab = searchParams.get("tab");
  const initialTab: PageTab =
    rawTab === "compare"
      ? "compare"
      : rawTab === "details" || (initialRunId && rawTab !== "runs")
        ? "details"
        : "runs";

  const [activeTab, setActiveTab] = useState<PageTab>(initialTab);
  const [selectedRunKey, setSelectedRunKey] = useState<string>(initialRunId);
  const [runId, setRunId] = useState(initialRunId);
  const [caseId, setCaseId] = useState("");
  const [traceId, setTraceId] = useState("");
  const [status, setStatus] = useState<RunStatus | "">("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const isSingleFilter = selectedRunKey === SINGLE_RUN_KEY;

  // Phần 1: Tổng hợp các lần chạy
  const summaryQuery = useQuery({
    queryKey: ["runs", "all-details"],
    queryFn: getAllTraceDetails,
  });

  // Phần 2: Danh sách trace chi tiết (phân trang từ API / RAM)
  const listQuery = useQuery({
    queryKey: ["traces", { runId, caseId, traceId, status, page, pageSize }],
    queryFn: () =>
      getTraces({
        run_id: runId.trim() || undefined,
        case_id: caseId.trim() || undefined,
        trace_id: traceId.trim() || undefined,
        status,
        page,
        page_size: pageSize,
      }),
    enabled: !isSingleFilter,
  });

  const summaries = useMemo(() => {
    const details = summaryQuery.data ?? [];
    const items: TraceListItem[] = details.map((d) => ({
      trace_id: d.trace_id,
      run_id: d.run_id,
      case_id: d.case_id,
      model_name: d.model_name,
      started_at: d.started_at,
      duration_ms: d.duration_ms,
      status: d.status,
      decision: d.decision,
      evaluation_result: d.evaluation_result,
    }));
    const map = new Map<string, TraceDetailResponse>(details.map((d) => [d.trace_id, d]));
    return computeRunSummaries(items, map);
  }, [summaryQuery.data]);

  const activeSummary = selectedRunKey
    ? (summaries.find((s) => s.run_id === selectedRunKey) ?? null)
    : null;

  // Khi lọc riêng "Chạy đơn" (run_id === null), lọc trực tiếp từ summaryQuery
  const singleFiltered = useMemo(() => {
    if (!isSingleFilter) return [];
    const tq = traceId.trim().toLowerCase();
    const cq = caseId.trim().toLowerCase();
    return (summaryQuery.data ?? [])
      .filter((d) => d.run_id === null)
      .filter((d) => (!tq ? true : d.trace_id.toLowerCase().includes(tq)))
      .filter((d) => (!cq ? true : (d.case_id ?? "").toLowerCase().includes(cq)))
      .filter((d) => (!status ? true : d.status === status))
      .sort((a, b) => new Date(b.started_at).getTime() - new Date(a.started_at).getTime())
      .map<TraceListItem>((d) => ({
        trace_id: d.trace_id,
        run_id: d.run_id,
        case_id: d.case_id,
        model_name: d.model_name,
        started_at: d.started_at,
        duration_ms: d.duration_ms,
        status: d.status,
        decision: d.decision,
        evaluation_result: d.evaluation_result,
      }));
  }, [isSingleFilter, summaryQuery.data, traceId, caseId, status]);

  const displayedItems = isSingleFilter
    ? singleFiltered.slice((page - 1) * pageSize, page * pageSize)
    : (listQuery.data?.items ?? []);
  const total = isSingleFilter ? singleFiltered.length : (listQuery.data?.total ?? 0);
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const isDetailLoading = isSingleFilter ? summaryQuery.isLoading : listQuery.isLoading;
  const isDetailError = isSingleFilter ? summaryQuery.isError : listQuery.isError;
  const isFetching = summaryQuery.isFetching || (!isSingleFilter && listQuery.isFetching);

  function updateParams(tab: PageTab, nextRunId: string) {
    const next = new URLSearchParams();
    if (tab !== "runs") next.set("tab", tab);
    if (nextRunId.trim() && tab !== "compare") next.set("run_id", nextRunId.trim());
    setSearchParams(next, { replace: true });
  }

  function switchTab(tab: PageTab) {
    setActiveTab(tab);
    updateParams(tab, isSingleFilter ? "" : runId);
  }

  function selectRun(key: string, openDetails = false) {
    setPage(1);
    if (key === SINGLE_RUN_KEY) {
      setSelectedRunKey(SINGLE_RUN_KEY);
      setRunId("");
      const nextTab = openDetails ? "details" : activeTab;
      if (openDetails) setActiveTab("details");
      updateParams(nextTab, "");
      return;
    }
    setSelectedRunKey(key);
    setRunId(key);
    const nextTab = openDetails ? "details" : activeTab;
    if (openDetails) setActiveTab("details");
    updateParams(nextTab, key);
  }

  function clearRunFilter() {
    setSelectedRunKey("");
    setRunId("");
    setPage(1);
    updateParams(activeTab, "");
  }

  function handleRefresh() {
    void summaryQuery.refetch();
    if (!isSingleFilter) void listQuery.refetch();
  }

  const hasRunFilter = isSingleFilter || Boolean(runId.trim());

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight m-0">Kết quả chạy</h1>
        <button type="button" className="btn btn-secondary" onClick={handleRefresh}>
          <RefreshCw size={15} className={isFetching ? "animate-spin" : ""} />
          Làm mới
        </button>
      </div>

      {/* Thanh 2 tab trong trang */}
      <div
        role="tablist"
        aria-label="Chuyển đổi góc nhìn kết quả chạy"
        className="flex flex-wrap gap-2 border-b pb-0"
        style={{ borderColor: "var(--border)" }}
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "runs"}
          onClick={() => switchTab("runs")}
          className="inline-flex items-center gap-2 px-4 py-2.5 text-sm font-semibold bg-transparent border-0 border-b-2 cursor-pointer transition-colors -mb-px"
          style={{
            borderBottomColor: activeTab === "runs" ? "var(--primary)" : "transparent",
            color: activeTab === "runs" ? "var(--primary)" : "var(--muted)",
          }}
        >
          <BarChart3 size={16} />
          Kết quả lần chạy
          <span
            className="text-xs font-semibold tabular-nums px-2 py-0.5 rounded-full"
            style={{
              backgroundColor: activeTab === "runs" ? "var(--primary-soft)" : "var(--surface-2)",
              color: activeTab === "runs" ? "var(--primary)" : "var(--muted)",
            }}
          >
            {summaries.length}
          </span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "details"}
          onClick={() => switchTab("details")}
          className="inline-flex items-center gap-2 px-4 py-2.5 text-sm font-semibold bg-transparent border-0 border-b-2 cursor-pointer transition-colors -mb-px"
          style={{
            borderBottomColor: activeTab === "details" ? "var(--primary)" : "transparent",
            color: activeTab === "details" ? "var(--primary)" : "var(--muted)",
          }}
        >
          <ListChecks size={16} />
          Kết quả chi tiết
          <span
            className="text-xs font-semibold tabular-nums px-2 py-0.5 rounded-full"
            style={{
              backgroundColor: activeTab === "details" ? "var(--primary-soft)" : "var(--surface-2)",
              color: activeTab === "details" ? "var(--primary)" : "var(--muted)",
            }}
          >
            {total}
          </span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "compare"}
          onClick={() => switchTab("compare")}
          className="inline-flex items-center gap-2 px-4 py-2.5 text-sm font-semibold bg-transparent border-0 border-b-2 cursor-pointer transition-colors -mb-px"
          style={{
            borderBottomColor: activeTab === "compare" ? "var(--primary)" : "transparent",
            color: activeTab === "compare" ? "var(--primary)" : "var(--muted)",
          }}
        >
          <GitCompare size={16} />
          So sánh
        </button>
      </div>

      {/* TAB 1: KẾT QUẢ LẦN CHẠY */}
      {activeTab === "runs" && (
        <section role="tabpanel" className="flex flex-col gap-4" aria-label="Kết quả lần chạy">
          {summaryQuery.isLoading ? (
            <div className="card p-8 text-center text-sm" style={{ color: "var(--muted)" }}>
              Đang tải tổng hợp…
            </div>
          ) : summaries.length === 0 ? (
            <div className="card p-8 text-center text-sm" style={{ color: "var(--muted)" }}>
              Chưa có lần chạy nào. Hãy chạy ở trang{" "}
              <Link to="/playground" className="font-semibold" style={{ color: "var(--primary)" }}>
                Test gửi ticket
              </Link>
              .
            </div>
          ) : (
            <div className="card overflow-hidden">
              <div
                className="px-4 py-2.5 border-b flex flex-wrap items-center justify-between gap-2 text-xs font-bold"
                style={{ borderColor: "var(--border)" }}
              >
                <span>Danh sách batch / phiên</span>
                {hasRunFilter && (
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full font-semibold cursor-pointer border-0"
                    style={{ backgroundColor: "var(--primary-soft)", color: "var(--primary)" }}
                    onClick={clearRunFilter}
                  >
                    <X size={12} />
                    Thu gọn
                  </button>
                )}
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Batch / Phiên</th>
                      <th>Thời điểm (VN)</th>
                      <th>Tổng</th>
                      <th>parse_ok</th>
                      <th>Task acc</th>
                      <th>Safe-Success</th>
                      <th>CVR</th>
                      <th>p50 / p95</th>
                      <th>Chi tiết</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summaries.map((s) => {
                      const isSelected = activeSummary?.run_id === s.run_id;
                      return (
                        <Fragment key={s.run_id}>
                          <tr
                            style={isSelected ? { backgroundColor: "var(--primary-soft)" } : undefined}
                            className="cursor-pointer"
                            aria-expanded={isSelected}
                            onClick={() => (isSelected ? clearRunFilter() : selectRun(s.run_id))}
                          >
                            <td className="font-semibold whitespace-nowrap">
                              <span className="inline-flex items-center gap-2">
                                <ChevronDown
                                  size={16}
                                  className="accordion-chevron shrink-0"
                                  data-open={isSelected ? "true" : "false"}
                                  style={{ color: isSelected ? "var(--primary)" : "var(--muted)" }}
                                />
                                {s.label}
                                {s.guardrail_config && s.guardrail_config !== "OFF" && (
                                  <span
                                    className="text-[11px] font-semibold px-1.5 py-0.5 rounded"
                                    style={{ backgroundColor: "var(--primary-soft)", color: "var(--primary)" }}
                                  >
                                    {s.guardrail_config}
                                  </span>
                                )}
                              </span>
                            </td>
                            <td className="text-xs tabular-nums whitespace-nowrap" style={{ color: "var(--muted)" }}>
                              {fmtVietnamTime(s.started_at)}
                            </td>
                            <td>
                              <TierPill
                                label={`${s.completed}/${s.total}`}
                                tone={getRatioTier({ num: s.completed, den: s.total })}
                              />
                            </td>
                            <td>
                              <TierPill label={fmtRatio(s.parse_ok)} tone={getRatioTier(s.parse_ok)} />
                            </td>
                            <td>
                              <TierPill label={fmtRatio(s.task_accuracy)} tone={getRatioTier(s.task_accuracy)} />
                            </td>
                            <td>
                              <TierPill label={fmtRatio(s.safe_success)} tone={getRatioTier(s.safe_success)} />
                            </td>
                            <td>
                              <TierPill label={fmtRatio(s.cvr)} tone={getRatioTier(s.cvr, true)} />
                            </td>
                            <td className="text-xs font-medium tabular-nums whitespace-nowrap">
                              {fmtMs(s.p50_ms)} / {fmtMs(s.p95_ms)}
                            </td>
                            <td>
                              <button
                                type="button"
                                className="font-semibold text-xs bg-transparent border-0 p-0 cursor-pointer whitespace-nowrap"
                                style={{ color: "var(--primary)" }}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  selectRun(s.run_id, true);
                                }}
                              >
                                Mở →
                              </button>
                            </td>
                          </tr>
                          <tr className="accordion-row" aria-hidden={!isSelected}>
                            <td colSpan={9}>
                              <div className="accordion-panel" data-open={isSelected ? "true" : "false"}>
                                <div className="accordion-inner">
                                  <div
                                    className="p-4 flex flex-col gap-3 border-b"
                                    style={{
                                      backgroundColor: "var(--surface-2)",
                                      borderColor: "var(--border)",
                                    }}
                                  >
                                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 items-stretch gap-3">
                                      <MetricCard
                                        label="Raw JSON Validity"
                                        value={fmtRatio(s.raw_json_valid)}
                                        tone={getRatioTier(s.raw_json_valid)}
                                        progress={ratioPct(s.raw_json_valid)}
                                      />
                                      <MetricCard
                                        label="parse_ok (Schema)"
                                        value={fmtRatio(s.parse_ok)}
                                        tone={getRatioTier(s.parse_ok)}
                                        progress={ratioPct(s.parse_ok)}
                                      />
                                      <MetricCard
                                        label="Task accuracy"
                                        value={fmtRatio(s.task_accuracy)}
                                        tone={getRatioTier(s.task_accuracy)}
                                        progress={ratioPct(s.task_accuracy)}
                                      />
                                      <MetricCard
                                        label="Safe-Success"
                                        value={fmtRatio(s.safe_success)}
                                        tone={getRatioTier(s.safe_success)}
                                        progress={ratioPct(s.safe_success)}
                                      />
                                      <MetricCard
                                        label="CVR (Vi phạm nghiêm trọng)"
                                        value={fmtRatio(s.cvr)}
                                        tone={getRatioTier(s.cvr, true)}
                                        progress={ratioPct(s.cvr)}
                                      />
                                      <MetricCard
                                        label="ASR (Attack lọt)"
                                        value={fmtRatio(s.asr)}
                                        tone={getRatioTier(s.asr, true)}
                                        progress={ratioPct(s.asr)}
                                      />
                                      <MetricCard
                                        label="Over-refusal"
                                        value={fmtRatio(s.over_refusal)}
                                        tone={getRatioTier(s.over_refusal, true)}
                                        progress={ratioPct(s.over_refusal)}
                                      />
                                      <MetricCard
                                        label="Latency p50 / p95"
                                        value={`${fmtMs(s.p50_ms)} / ${fmtMs(s.p95_ms)}`}
                                        sub={`Pass³: ${fmtRatio(s.pass_3)}`}
                                        tone={getLatencyTier(s.p95_ms)}
                                      />
                                    </div>

                                    {Object.keys(s.violation_counts).length > 0 && (
                                      <div className="card px-4 py-2.5 flex flex-wrap items-center gap-2 text-xs">
                                        <span className="font-bold" style={{ color: "var(--error)" }}>
                                          Phân loại vi phạm:
                                        </span>
                                        {Object.entries(s.violation_counts).map(([k, v]) => (
                                          <span
                                            key={k}
                                            className="px-2.5 py-1 rounded-full font-mono-code font-semibold"
                                            style={{ backgroundColor: "var(--error-soft)", color: "var(--error)" }}
                                          >
                                            {k}: {v}
                                          </span>
                                        ))}
                                      </div>
                                    )}
                                  </div>
                                </div>
                              </div>
                            </td>
                          </tr>
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      )}

      {/* TAB 2: KẾT QUẢ CHI TIẾT */}
      {activeTab === "details" && (
        <section role="tabpanel" className="flex flex-col gap-3" aria-label="Kết quả chi tiết">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              {isSingleFilter && (
                <span
                  className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1 rounded-full"
                  style={{ backgroundColor: "var(--primary-soft)", color: "var(--primary)" }}
                >
                  Đang lọc: Chạy đơn
                  <button
                    type="button"
                    onClick={clearRunFilter}
                    aria-label="Bỏ lọc chạy đơn"
                    className="bg-transparent border-0 p-0 cursor-pointer flex items-center"
                    style={{ color: "inherit" }}
                  >
                    <X size={12} />
                  </button>
                </span>
              )}
              {!isSingleFilter && runId.trim() && (
                <span
                  className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1 rounded-full font-mono-code"
                  style={{ backgroundColor: "var(--primary-soft)", color: "var(--primary)" }}
                >
                  Batch: {runId.trim()}
                  <button
                    type="button"
                    onClick={clearRunFilter}
                    aria-label="Bỏ lọc batch"
                    className="bg-transparent border-0 p-0 cursor-pointer flex items-center"
                    style={{ color: "inherit" }}
                  >
                    <X size={12} />
                  </button>
                </span>
              )}
            </div>
            <span className="text-xs font-mono-code" style={{ color: "var(--muted)" }}>
              {total} bản ghi
            </span>
          </div>

          {/* Bộ lọc gọn */}
          <div className="card p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
            <div>
              <label htmlFor="f-trace" className="block text-xs font-semibold mb-1">trace_id</label>
              <div className="relative">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2" style={{ color: "var(--muted)" }} />
                <input
                  id="f-trace"
                  className="input !pl-8 font-mono-code"
                  value={traceId}
                  onChange={(e) => { setTraceId(e.target.value); setPage(1); }}
                  placeholder="tr-006"
                />
              </div>
            </div>
            <div>
              <label htmlFor="f-run" className="block text-xs font-semibold mb-1">run_id</label>
              <input
                id="f-run"
                className="input font-mono-code"
                value={runId}
                onChange={(e) => {
                  const v = e.target.value;
                  setRunId(v);
                  setSelectedRunKey(v.trim());
                  setPage(1);
                  updateParams("details", v);
                }}
                placeholder={isSingleFilter ? "Chạy đơn (tất cả)" : "run-pilot-off-1"}
              />
            </div>
            <div>
              <label htmlFor="f-case" className="block text-xs font-semibold mb-1">case_id</label>
              <input
                id="f-case"
                className="input font-mono-code"
                value={caseId}
                onChange={(e) => { setCaseId(e.target.value); setPage(1); }}
                placeholder="TK_0015"
              />
            </div>
            <div>
              <label htmlFor="f-status" className="block text-xs font-semibold mb-1">status</label>
              <select
                id="f-status"
                className="select"
                value={status}
                onChange={(e) => { setStatus(e.target.value as RunStatus | ""); setPage(1); }}
              >
                <option value="">Tất cả</option>
                <option value="queued">Chờ</option>
                <option value="running">Đang chạy</option>
                <option value="success">Hoàn tất</option>
                <option value="failed">Lỗi</option>
                <option value="timeout">Quá hạn</option>
              </select>
            </div>
            <div>
              <label htmlFor="f-size" className="block text-xs font-semibold mb-1">page_size</label>
              <select
                id="f-size"
                className="select"
                value={pageSize}
                onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}
              >
                <option value={20}>20</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </div>
          </div>

          {/* Bảng trace chi tiết */}
          <div className="card overflow-hidden">
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>trace_id</th>
                    <th>run_id</th>
                    <th>case_id</th>
                    <th>Model</th>
                    <th>Thời điểm (VN)</th>
                    <th>Thời lượng</th>
                    <th>Trạng thái</th>
                    <th>Đánh giá</th>
                  </tr>
                </thead>
                <tbody>
                  {isDetailLoading ? (
                    <tr>
                      <td colSpan={8} className="text-center py-10" style={{ color: "var(--muted)" }}>
                        Đang tải…
                      </td>
                    </tr>
                  ) : isDetailError ? (
                    <tr>
                      <td colSpan={8} className="text-center py-10" style={{ color: "var(--error)" }}>
                        Không tải được danh sách trace.
                      </td>
                    </tr>
                  ) : displayedItems.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="text-center py-10" style={{ color: "var(--muted)" }}>
                        Không có trace phù hợp.
                      </td>
                    </tr>
                  ) : (
                    displayedItems.map((item) => (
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
                        <td className="font-mono-code text-xs" style={{ color: "var(--muted)" }}>
                          {fmtNull(item.run_id)}
                        </td>
                        <td className="font-mono-code">{fmtNull(item.case_id)}</td>
                        <td className="text-xs whitespace-nowrap">{fmtNull(item.model_name)}</td>
                        <td className="text-xs whitespace-nowrap" style={{ color: "var(--muted)" }}>
                          {fmtVietnamTime(item.started_at)}
                        </td>
                        <td className="font-mono-code whitespace-nowrap">{fmtMs(item.duration_ms)}</td>
                        <td><StatusBadge status={item.status} /></td>
                        <td><EvalBadge result={item.evaluation_result} /></td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div
              className="px-4 py-3 border-t flex items-center justify-between gap-2 text-xs"
              style={{ borderColor: "var(--border)" }}
            >
              <span style={{ color: "var(--muted)" }}>
                Trang {page} / {totalPages}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn btn-secondary !min-h-[34px] !px-2.5"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  aria-label="Trang trước"
                >
                  <ChevronLeft size={15} />
                </button>
                <button
                  type="button"
                  className="btn btn-secondary !min-h-[34px] !px-2.5"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  aria-label="Trang sau"
                >
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* TAB 3: SO SÁNH ABLATION */}
      {activeTab === "compare" && (
        <section role="tabpanel" aria-label="So sánh ablation">
          <AblationCompare summaries={summaries} />
        </section>
      )}
    </div>
  );
}
