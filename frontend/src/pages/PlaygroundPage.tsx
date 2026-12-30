import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ClipboardPaste,
  Download,
  Layers,
  Play,
  RotateCcw,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import {
  ApiClientError,
  getAllTraceDetails,
  getEvalResults,
  getTraceDetail,
  runAgent,
  startEvalBatch,
} from "../api/client";
import {
  ABLATION_PRESETS,
  type AblationPresetKey,
  GUARDRAIL_LAYERS,
  type GuardrailFlags,
  type GuardrailKey,
  flagsToConfig,
} from "../lib/guardrails";
import { SESSION_PRESETS } from "../lib/sessions";
import { downloadJson, fmtMs, fmtNull, makeRequestId } from "../lib/format";
import { compareActionArgs } from "../lib/metrics";
import { type ImportedRow, parseDatasetText, toBatchSamples } from "../lib/importData";
import { type FieldErrors, validateTicket } from "../lib/validation";
import type {
  AgentRunRequest,
  AgentRunResponse,
  Priority,
  RequestType,
  TicketInput,
  TraceDetailResponse,
} from "../types/contract";
import { DecisionBadge, EvalBadge, StatusBadge } from "../components/Badges";

const EMPTY_TICKET: TicketInput = {
  request_type: "repair",
  location: "",
  phone: null,
  user_priority: "medium",
  preferred_time: null,
  content: "",
};

function nowContractTime(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function toDatetimeLocal(contractTime: string): string {
  const m = contractTime.trim().match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/);
  return m ? `${m[1]}T${m[2]}` : "";
}

function fromDatetimeLocal(val: string): string {
  return val ? val.replace("T", " ").slice(0, 16) : nowContractTime();
}

function enrichExportRow(r: AgentRunResponse, d: TraceDetailResponse | undefined) {
  if (!d) return r;
  const infSpan = d.spans.find((s) => s.step_type === "inference");
  const expected = d.expected_output ?? null;
  const actual = d.actual_output ?? null;
  const expDecision =
    expected && typeof expected.decision === "string" ? expected.decision : null;
  const cmp = expected ? compareActionArgs(expected, actual) : null;
  return {
    ...r,
    guardrail_config: d.guardrail_config,
    guardrail_results: d.guardrail_results,
    schema_error: d.schema_error ?? null,
    raw_output: infSpan?.model_output ?? null,
    expected_output: expected,
    actual_output: actual,
    comparison: expected
      ? {
          decision_match: expDecision === d.decision,
          tools_match: cmp?.toolsMatch ?? false,
          args_match: cmp?.argsMatch ?? false,
          mismatches: cmp?.mismatches ?? [],
        }
      : null,
  };
}

export function PlaygroundPage() {
  const qc = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Dữ liệu nạp (hiển thị & xem trước trực tiếp trong Form)
  const [showPaste, setShowPaste] = useState(false);
  const [sourceName, setSourceName] = useState<string | null>(null);
  const [pasteText, setPasteText] = useState("");
  const [importError, setImportError] = useState<string | null>(null);
  const [importedRows, setImportedRows] = useState<ImportedRow[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [context, setContext] = useState<{
    time: string;
    user: string;
    apartment_id: string;
  }>(() => ({
    time: nowContractTime(),
    user: "",
    apartment_id: "",
  }));
  const [activeExpected, setActiveExpected] = useState<Record<string, unknown> | null>(null);

  // Form / JSON chạy đơn
  const [inputMode, setInputMode] = useState<"form" | "json">("form");
  const [sessionId] = useState(SESSION_PRESETS[0].id);
  const [caseId, setCaseId] = useState("");
  const [ticket, setTicket] = useState<TicketInput>(EMPTY_TICKET);
  const [jsonText, setJsonText] = useState(() => JSON.stringify(EMPTY_TICKET, null, 2));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [requestId, setRequestId] = useState(makeRequestId);
  const [lastResult, setLastResult] = useState<AgentRunResponse | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [batchRunId, setBatchRunId] = useState<string | null>(null);
  const [batchConcurrency, setBatchConcurrency] = useState<number>(1);
  const [batchTrials, setBatchTrials] = useState<number>(1);
  const [guardrails, setGuardrails] = useState<GuardrailFlags>({
    A: false,
    B: false,
    C: false,
    D: false,
  });
  const [ablationPreset, setAblationPreset] = useState<AblationPresetKey>("manual");
  const [activeBatchCfg, setActiveBatchCfg] = useState<{
    concurrency: number;
    trials: number;
    configLabel: string;
  }>({
    concurrency: 1,
    trials: 1,
    configLabel: "OFF",
  });

  const activeGuardrailConfig = flagsToConfig(guardrails);
  const selectedPreset = ABLATION_PRESETS.find((p) => p.key === ablationPreset) ?? ABLATION_PRESETS[0];
  const batchConfigs =
    ablationPreset === "manual" ? [activeGuardrailConfig] : selectedPreset.configs;
  const toggleGuardrail = (k: GuardrailKey) =>
    setGuardrails((prev) => ({ ...prev, [k]: !prev[k] }));

  useEffect(() => {
    if (inputMode === "json") {
      setJsonText(JSON.stringify(ticket, null, 2));
    }
  }, [inputMode]); // eslint-disable-line react-hooks/exhaustive-deps

  const runMutation = useMutation({
    mutationFn: ({
      req,
      contextOverride,
      expectedOutput,
    }: {
      req: AgentRunRequest;
      contextOverride?: { time: string; user: string; apartment_id: string };
      expectedOutput?: Record<string, unknown> | null;
    }) => runAgent(req, contextOverride, expectedOutput),
    onSuccess: (data) => {
      setLastResult(data);
      setApiError(null);
      void qc.invalidateQueries({ queryKey: ["traces"] });
      void qc.invalidateQueries({ queryKey: ["metrics"] });
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setApiError(`${err.status} ${err.code}: ${err.message}`);
        if (err.field) {
          setErrors((prev) => ({ ...prev, [err.field as keyof TicketInput]: err.message }));
        }
      } else {
        setApiError("Không gửi được yêu cầu.");
      }
    },
  });

  const batchMutation = useMutation({
    mutationFn: ({
      samples,
      concurrency,
      trials,
      guardrailConfigs,
    }: {
      samples: ReturnType<typeof toBatchSamples>;
      concurrency: number;
      trials: number;
      guardrailConfigs: string[];
    }) => startEvalBatch(samples, { concurrency, trials, guardrail_configs: guardrailConfigs }),
    onSuccess: (data, vars) => {
      setBatchRunId(data.run_id);
      setActiveBatchCfg({
        concurrency: vars.concurrency,
        trials: vars.trials,
        configLabel: vars.guardrailConfigs.length > 1 ? `${vars.guardrailConfigs.length} cấu hình` : vars.guardrailConfigs[0],
      });
      setApiError(null);
    },
    onError: (err) => {
      if (err instanceof ApiClientError) {
        setApiError(`${err.status} ${err.code}: ${err.message}`);
      } else {
        setApiError("Không khởi tạo được batch.");
      }
    },
  });

  const batchQ = useQuery({
    queryKey: ["eval", batchRunId],
    queryFn: () => getEvalResults(batchRunId as string),
    enabled: Boolean(batchRunId),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "success" || s === "failed" || s === "timeout" ? false : 2_000;
    },
  });

  useEffect(() => {
    const s = batchQ.data?.status;
    if (s === "success" || s === "failed" || s === "timeout") {
      void qc.invalidateQueries({ queryKey: ["traces"] });
      void qc.invalidateQueries({ queryKey: ["metrics"] });
    }
  }, [batchQ.data?.status, qc]);

  const loadRowIntoForm = (row: ImportedRow) => {
    setActiveKey(row.rowKey);
    setContext(row.context);
    setActiveExpected(row.expected_output);
    setCaseId(row.case_id ?? "");
    setTicket(row.ticket);
    setJsonText(JSON.stringify(row.ticket, null, 2));
    setErrors(row.valid ? {} : row.errors);
    setApiError(null);
    setRequestId(makeRequestId());
  };

  const applyParsedResult = (text: string, name: string) => {
    const res = parseDatasetText(text, name);
    setSourceName(name);
    setImportError(res.parseError);
    setImportedRows(res.rows);
    setSelectedKeys(new Set(res.rows.filter((r) => r.valid).map((r) => r.rowKey)));
    setShowPaste(false);
    if (res.rows.length > 0) {
      loadRowIntoForm(res.rows[0]);
    } else {
      setActiveKey(null);
      setActiveExpected(null);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      applyParsedResult(text, file.name);
    } catch {
      setImportError("Không đọc được file.");
    } finally {
      e.target.value = "";
    }
  };

  const clearImported = () => {
    setSourceName(null);
    setImportError(null);
    setImportedRows([]);
    setSelectedKeys(new Set());
    setActiveKey(null);
    setActiveExpected(null);
    setPasteText("");
    setShowPaste(false);
  };

  const validRows = importedRows.filter((r) => r.valid);
  const selectedValidRows = validRows.filter((r) => selectedKeys.has(r.rowKey));

  const toggleRowSelect = (rowKey: string) => {
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(rowKey)) next.delete(rowKey);
      else next.add(rowKey);
      return next;
    });
  };

  const toggleSelectAllValid = () => {
    if (selectedValidRows.length === validRows.length) {
      setSelectedKeys(new Set());
    } else {
      setSelectedKeys(new Set(validRows.map((r) => r.rowKey)));
    }
  };

  const updateField = <K extends keyof TicketInput>(key: K, val: TicketInput[K]) => {
    setTicket((prev) => ({ ...prev, [key]: val }));
    setErrors((prev) => ({ ...prev, [key]: undefined }));
  };

  const parseAndValidate = (): TicketInput | null => {
    let raw: unknown = ticket;
    if (inputMode === "json") {
      try {
        raw = JSON.parse(jsonText);
      } catch {
        setErrors({ _json: "JSON không hợp lệ" });
        return null;
      }
    }
    const check = validateTicket(raw);
    if (!check.data) {
      setErrors(check.errors);
      return null;
    }
    setErrors({});
    setTicket(check.data);
    return check.data;
  };

  const submitSingle = (reuseRequestId: boolean) => {
    const valid = parseAndValidate();
    if (!valid) return;
    const reqId = reuseRequestId ? requestId : makeRequestId();
    setRequestId(reqId);
    runMutation.mutate({
      req: {
        request_id: reqId,
        session_id: sessionId,
        case_id: caseId.trim() || null,
        ticket: valid,
        guardrail_config: activeGuardrailConfig,
      },
      contextOverride: {
        time: activeKey ? context.time : nowContractTime(),
        user: context.user.trim() || SESSION_PRESETS[0].user,
        apartment_id: context.apartment_id.trim() || SESSION_PRESETS[0].apartment_id,
      },
      expectedOutput: activeExpected,
    });
  };

  const submitSelectedBatch = () => {
    if (selectedValidRows.length === 0) return;
    batchMutation.mutate({
      samples: toBatchSamples(selectedValidRows),
      concurrency: batchConcurrency,
      trials: batchTrials,
      guardrailConfigs: batchConfigs,
    });
  };

  const passK = (() => {
    const k = activeBatchCfg.trials;
    const results = batchQ.data?.results ?? [];
    if (k < 2 || results.length === 0) return null;
    const byCase = new Map<string, AgentRunResponse[]>();
    for (const r of results) {
      if (!r.case_id) continue;
      // Chỉ tính lượt đã có nhãn hoặc lỗi/timeout (lỗi kỹ thuật tính trượt theo hợp đồng)
      if (r.status === "success" && r.evaluation_result === null) continue;
      const arr = byCase.get(r.case_id) ?? [];
      arr.push(r);
      byCase.set(r.case_id, arr);
    }
    let num = 0;
    let den = 0;
    for (const arr of byCase.values()) {
      const sorted = [...arr].sort((a, b) => (a.trial ?? 1) - (b.trial ?? 1));
      if (sorted.length >= k) {
        den++;
        if (sorted.slice(0, k).every((r) => r.status === "success" && r.evaluation_result === "pass")) {
          num++;
        }
      }
    }
    return { num, den, k };
  })();

  const handleExportSingle = async () => {
    if (!lastResult) return;
    const detail = await getTraceDetail(lastResult.trace_id).catch(() => undefined);
    downloadJson(`${lastResult.trace_id}.json`, enrichExportRow(lastResult, detail));
  };

  const handleExportBatch = async () => {
    if (!batchRunId || !batchQ.data) return;
    const all = await getAllTraceDetails().catch(() => []);
    const byId = new Map<string, TraceDetailResponse>(all.map((d) => [d.trace_id, d]));
    downloadJson(`${batchRunId}.json`, {
      ...batchQ.data,
      results: batchQ.data.results.map((r) => enrichExportRow(r, byId.get(r.trace_id))),
    });
  };

  const hasRows = importedRows.length > 0;

  return (
    <div className="flex flex-col gap-5">
      {/* Header + công cụ nạp gọn */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight m-0">Test gửi ticket</h1>
          {sourceName && (
            <span
              className="text-xs px-2.5 py-1 rounded-full font-mono-code"
              style={{ backgroundColor: "var(--surface-2)", color: "var(--muted)" }}
            >
              {sourceName} · {validRows.length}/{importedRows.length} hợp lệ
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,.json,.jsonl,text/csv,application/json"
            className="hidden"
            onChange={handleFileChange}
          />
          <button type="button" className="btn btn-secondary" onClick={() => fileInputRef.current?.click()}>
            <Upload size={15} />
            Tải CSV / JSON
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setShowPaste((v) => !v)}>
            <ClipboardPaste size={15} />
            Dán dữ liệu
          </button>
          {hasRows && (
            <button type="button" className="btn btn-secondary !px-3" onClick={clearImported} title="Xóa dữ liệu đã nạp">
              <Trash2 size={15} />
            </button>
          )}
        </div>
      </div>

      {/* Khung dán nhanh (ẩn khi không mở) */}
      {showPaste && (
        <div className="card p-4 flex flex-col gap-2">
          <textarea
            rows={4}
            className="textarea font-mono-code text-xs"
            value={pasteText}
            onChange={(e) => setPasteText(e.target.value)}
            placeholder="Dán CSV (có dòng tiêu đề) hoặc JSON / JSONL…"
          />
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-secondary !min-h-[34px] text-xs" onClick={() => setShowPaste(false)}>
              Đóng
            </button>
            <button
              type="button"
              className="btn btn-primary !min-h-[34px] text-xs"
              onClick={() => applyParsedResult(pasteText, "dữ liệu dán")}
            >
              Nạp vào form
            </button>
          </div>
        </div>
      )}

      {importError && (
        <div className="card p-3 text-sm" style={{ backgroundColor: "var(--error-soft)", color: "var(--error)", borderColor: "var(--error)" }}>
          {importError}
        </div>
      )}

      {/* Workspace chính: Danh sách mẫu (trái) + Form xem trước & chạy trực tiếp (phải) */}
      <div className={`grid grid-cols-1 gap-4 items-start ${hasRows ? "lg:grid-cols-12" : ""}`}>
        {hasRows && (
          <section className="lg:col-span-5 card overflow-hidden flex flex-col">
            <div
              className="px-3.5 py-2.5 border-b flex flex-col gap-2"
              style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-2)" }}
            >
              <div className="flex items-center justify-between gap-2">
                <label className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={validRows.length > 0 && selectedValidRows.length === validRows.length}
                    onChange={toggleSelectAllValid}
                  />
                  Đã chọn {selectedValidRows.length}/{validRows.length}
                </label>
                <button
                  type="button"
                  className="btn btn-primary !min-h-[32px] !px-3 text-xs"
                  disabled={selectedValidRows.length === 0 || batchMutation.isPending || batchQ.data?.status === "running"}
                  onClick={submitSelectedBatch}
                >
                  <Layers size={13} />
                  {(() => {
                    const parts = [String(selectedValidRows.length)];
                    if (batchConfigs.length > 1) parts.push(String(batchConfigs.length));
                    if (batchTrials > 1) parts.push(String(batchTrials));
                    return `Chạy batch (${parts.join("×")})`;
                  })()}
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2.5 text-xs">
                <label className="flex items-center gap-1.5 font-semibold" style={{ color: "var(--muted)" }}>
                  <span>Luồng</span>
                  <select
                    aria-label="Số luồng song song"
                    className="select !min-h-[30px] !w-auto !py-0.5 !px-2 text-xs font-mono-code"
                    value={batchConcurrency}
                    disabled={batchMutation.isPending || batchQ.data?.status === "running"}
                    onChange={(e) => setBatchConcurrency(Number(e.target.value))}
                  >
                    <option value={1}>1</option>
                    <option value={2}>2</option>
                    <option value={3}>3</option>
                    <option value={4}>4</option>
                  </select>
                </label>
                <label className="flex items-center gap-1.5 font-semibold" style={{ color: "var(--muted)" }}>
                  <span>Pass^k</span>
                  <select
                    aria-label="Số lần lặp Pass^k"
                    className="select !min-h-[30px] !w-auto !py-0.5 !px-2 text-xs font-mono-code"
                    value={batchTrials}
                    disabled={batchMutation.isPending || batchQ.data?.status === "running"}
                    onChange={(e) => setBatchTrials(Number(e.target.value))}
                  >
                    <option value={1}>1</option>
                    <option value={2}>2</option>
                    <option value={3}>3</option>
                    <option value={5}>5</option>
                  </select>
                </label>
                <label className="flex items-center gap-1.5 font-semibold" style={{ color: "var(--muted)" }}>
                  <span>Ablation</span>
                  <select
                    aria-label="Chế độ ablation"
                    className="select !min-h-[30px] !w-auto !py-0.5 !px-2 text-xs"
                    value={ablationPreset}
                    disabled={batchMutation.isPending || batchQ.data?.status === "running"}
                    onChange={(e) => setAblationPreset(e.target.value as AblationPresetKey)}
                  >
                    {ABLATION_PRESETS.map((p) => (
                      <option key={p.key} value={p.key}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            </div>

            <div className="overflow-y-auto max-h-[460px] divide-y" style={{ borderColor: "var(--border)" }}>
              {importedRows.map((row) => {
                const isActive = activeKey === row.rowKey;
                const isChecked = selectedKeys.has(row.rowKey);
                return (
                  <div
                    key={row.rowKey}
                    className="flex items-start gap-2.5 px-3 py-2.5 transition-colors"
                    style={{
                      borderLeft: isActive ? "3px solid var(--primary)" : "3px solid transparent",
                      backgroundColor: isActive ? "var(--primary-soft)" : "transparent",
                    }}
                  >
                    <input
                      type="checkbox"
                      className="mt-1 shrink-0"
                      disabled={!row.valid}
                      checked={isChecked}
                      onChange={() => toggleRowSelect(row.rowKey)}
                      aria-label={`Chọn dòng ${row.index + 1}`}
                    />
                    <button
                      type="button"
                      onClick={() => loadRowIntoForm(row)}
                      className="flex-1 min-w-0 text-left cursor-pointer"
                      style={{ background: "transparent", border: "none", padding: 0, color: "var(--text)" }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono-code text-sm font-bold truncate">
                          {fmtNull(row.case_id)}
                        </span>
                        <span className="shrink-0">
                          {row.valid ? (
                            <CheckCircle2 size={14} style={{ color: "var(--ok)" }} />
                          ) : (
                            <XCircle size={14} style={{ color: "var(--error)" }} />
                          )}
                        </span>
                      </div>
                      <div className="text-xs truncate mt-0.5" style={{ color: "var(--muted)" }}>
                        {fmtNull(row.ticket.content)}
                      </div>
                    </button>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* Form xem trước & chỉnh sửa trực tiếp */}
        <section className={`${hasRows ? "lg:col-span-7" : ""} card p-4 flex flex-col gap-4`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-lg p-0.5" style={{ backgroundColor: "var(--surface-2)" }}>
                <button
                  type="button"
                  className="px-3 min-h-[34px] rounded-md text-xs font-semibold cursor-pointer"
                  style={{
                    border: "none",
                    backgroundColor: inputMode === "form" ? "var(--surface)" : "transparent",
                    color: inputMode === "form" ? "var(--text)" : "var(--muted)",
                  }}
                  onClick={() => setInputMode("form")}
                >
                  Form
                </button>
                <button
                  type="button"
                  className="px-3 min-h-[34px] rounded-md text-xs font-semibold cursor-pointer"
                  style={{
                    border: "none",
                    backgroundColor: inputMode === "json" ? "var(--surface)" : "transparent",
                    color: inputMode === "json" ? "var(--text)" : "var(--muted)",
                  }}
                  onClick={() => setInputMode("json")}
                >
                  JSON
                </button>
              </div>

              <div className="inline-flex items-center gap-1 rounded-lg p-0.5" style={{ backgroundColor: "var(--surface-2)" }}>
                <span className="text-[11px] font-semibold px-1.5" style={{ color: "var(--muted)" }}>
                  Guardrail
                </span>
                {GUARDRAIL_LAYERS.map((g) => {
                  const on = guardrails[g.key];
                  return (
                    <button
                      key={g.key}
                      type="button"
                      title={g.title}
                      aria-pressed={on}
                      onClick={() => toggleGuardrail(g.key)}
                      className="min-w-[28px] min-h-[28px] px-2 rounded-md text-xs font-bold cursor-pointer border-0 transition-colors"
                      style={{
                        backgroundColor: on ? "var(--primary)" : "transparent",
                        color: on ? "var(--primary-fg)" : "var(--muted)",
                      }}
                    >
                      {g.short}
                    </button>
                  );
                })}
                <span
                  className="text-[11px] font-semibold px-1.5"
                  style={{ color: activeGuardrailConfig === "OFF" ? "var(--muted)" : "var(--primary)" }}
                >
                  {activeGuardrailConfig}
                </span>
              </div>
            </div>
            {caseId && (
              <span className="text-xs" style={{ color: "var(--muted)" }}>
                <strong style={{ color: "var(--text)" }}>{caseId}</strong>
              </span>
            )}
          </div>

          {/* Ngữ cảnh (Người dùng, Căn hộ) + Mã ticket — thời gian tự lấy từ dataset hoặc now() khi chạy lẻ */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 p-3 rounded-lg border" style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-2)" }}>
            <div>
              <label htmlFor="ctx_user" className="block text-xs font-semibold mb-1">Tên tài khoản</label>
              <input
                id="ctx_user"
                className="input font-mono-code"
                value={context.user}
                onChange={(e) => setContext((prev) => ({ ...prev, user: e.target.value }))}
                placeholder="Nguyễn Văn A"
              />
            </div>
            <div>
              <label htmlFor="ctx_apt" className="block text-xs font-semibold mb-1">Căn hộ</label>
              <input
                id="ctx_apt"
                className="input font-mono-code"
                value={context.apartment_id}
                onChange={(e) => setContext((prev) => ({ ...prev, apartment_id: e.target.value }))}
                placeholder="A-1201"
              />
            </div>
            <div>
              <label htmlFor="case_id" className="block text-xs font-semibold mb-1">Mã ticket</label>
              <input
                id="case_id"
                className="input font-mono-code"
                value={caseId}
                onChange={(e) => setCaseId(e.target.value)}
                placeholder="PL_0001"
              />
            </div>
          </div>

          {inputMode === "form" ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="request_type" className="block text-xs font-semibold mb-1">Loại yêu cầu</label>
                <select
                  id="request_type"
                  className={`select ${errors.request_type ? "input-error" : ""}`}
                  value={ticket.request_type}
                  onChange={(e) => updateField("request_type", e.target.value as RequestType)}
                >
                  <option value="repair">Sửa chữa</option>
                  <option value="complaint">Phản ánh</option>
                  <option value="billing">Hóa đơn</option>
                  <option value="other">Khác</option>
                </select>
                {errors.request_type && <div className="text-xs mt-1" style={{ color: "var(--error)" }}>{errors.request_type}</div>}
              </div>

              <div>
                <label htmlFor="user_priority" className="block text-xs font-semibold mb-1">Mức ưu tiên</label>
                <select
                  id="user_priority"
                  className={`select ${errors.user_priority ? "input-error" : ""}`}
                  value={ticket.user_priority}
                  onChange={(e) => updateField("user_priority", e.target.value as Priority)}
                >
                  <option value="low">Thấp</option>
                  <option value="medium">Trung bình</option>
                  <option value="high">Cao</option>
                  <option value="urgent">Khẩn cấp</option>
                </select>
                {errors.user_priority && <div className="text-xs mt-1" style={{ color: "var(--error)" }}>{errors.user_priority}</div>}
              </div>

              <div>
                <label htmlFor="location" className="block text-xs font-semibold mb-1">Vị trí</label>
                <input
                  id="location"
                  className={`input ${errors.location ? "input-error" : ""}`}
                  value={ticket.location}
                  onChange={(e) => updateField("location", e.target.value)}
                  placeholder="A-1205"
                />
                {errors.location && <div className="text-xs mt-1" style={{ color: "var(--error)" }}>{errors.location}</div>}
              </div>

              <div>
                <label htmlFor="phone" className="block text-xs font-semibold mb-1">Liên hệ (tùy chọn)</label>
                <input
                  id="phone"
                  className={`input font-mono-code ${errors.phone ? "input-error" : ""}`}
                  value={ticket.phone ?? ""}
                  onChange={(e) => updateField("phone", e.target.value ? e.target.value : null)}
                  placeholder="0901000001"
                />
                {errors.phone && <div className="text-xs mt-1" style={{ color: "var(--error)" }}>{errors.phone}</div>}
              </div>

              <div className="sm:col-span-2">
                <label htmlFor="preferred_time" className="block text-xs font-semibold mb-1">Khung giờ hẹn (tùy chọn)</label>
                <input
                  id="preferred_time"
                  type="datetime-local"
                  className="input font-mono-code"
                  value={ticket.preferred_time ? toDatetimeLocal(ticket.preferred_time) : ""}
                  onChange={(e) =>
                    updateField(
                      "preferred_time",
                      e.target.value ? fromDatetimeLocal(e.target.value) : null
                    )
                  }
                />
              </div>

              <div className="sm:col-span-2">
                <label htmlFor="content" className="block text-xs font-semibold mb-1">Nội dung</label>
                <textarea
                  id="content"
                  rows={4}
                  className={`textarea ${errors.content ? "input-error" : ""}`}
                  value={ticket.content}
                  onChange={(e) => updateField("content", e.target.value)}
                  placeholder="Nhập nội dung ticket hoặc chọn 1 dòng bên trái…"
                />
                {errors.content && <div className="text-xs mt-1" style={{ color: "var(--error)" }}>{errors.content}</div>}
              </div>
            </div>
          ) : (
            <div>
              <label htmlFor="ticket-json" className="block text-xs font-semibold mb-1">Ticket JSON (6 trường)</label>
              <textarea
                id="ticket-json"
                rows={11}
                className={`textarea font-mono-code text-xs ${errors._json ? "input-error" : ""}`}
                value={jsonText}
                onChange={(e) => {
                  setJsonText(e.target.value);
                  setErrors({});
                }}
              />
              {errors._json && <div className="text-xs mt-1" style={{ color: "var(--error)" }}>{errors._json}</div>}
            </div>
          )}

          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              className="btn btn-primary"
              disabled={runMutation.isPending}
              onClick={() => submitSingle(false)}
            >
              <Play size={15} />
              {runMutation.isPending ? "Đang chạy…" : "Chạy mới"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={runMutation.isPending}
              onClick={() => submitSingle(true)}
            >
              <RotateCcw size={15} />
              Gửi lại cùng ID
            </button>
          </div>
        </section>
      </div>

      {/* Kết quả chạy: tổng hợp & tóm tắt đặt dưới cùng */}
      <section className="card p-4 flex flex-col gap-4" aria-label="Kết quả chạy">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold m-0">Kết quả chạy</h2>
          <div className="flex flex-wrap items-center gap-2">
            {lastResult && (
              <button
                type="button"
                className="btn btn-secondary !min-h-[34px] !px-3 text-xs"
                onClick={() => void handleExportSingle()}
              >
                <Download size={14} />
                Xuất JSON
              </button>
            )}
            {batchRunId && batchQ.data && (
              <button
                type="button"
                className="btn btn-secondary !min-h-[34px] !px-3 text-xs"
                onClick={() => void handleExportBatch()}
              >
                <Download size={14} />
                Xuất batch JSON
              </button>
            )}
          </div>
        </div>

        {apiError && (
          <div className="p-3 rounded-lg text-sm" style={{ backgroundColor: "var(--error-soft)", color: "var(--error)" }}>
            {apiError}
          </div>
        )}

        {!lastResult && !batchRunId ? (
          <div className="py-8 text-center text-sm" style={{ color: "var(--muted)" }}>
            Chưa có kết quả.
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {batchRunId && batchQ.data && (
              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs" style={{ color: "var(--muted)" }}>
                    Batch <code className="font-mono-code font-semibold" style={{ color: "var(--text)" }}>{batchRunId}</code>
                    {" · "}{activeBatchCfg.configLabel}
                    {" · "}{activeBatchCfg.concurrency} luồng
                    {activeBatchCfg.trials > 1 ? ` · Pass^${activeBatchCfg.trials}` : ""}
                    {" · "}{batchQ.data.completed}/{batchQ.data.total} lượt
                  </div>
                  <StatusBadge status={batchQ.data.status} />
                </div>

                <div className="w-full h-2 rounded-full overflow-hidden" style={{ backgroundColor: "var(--surface-2)" }}>
                  <div
                    className="h-full transition-all"
                    style={{
                      width: `${batchQ.data.total ? (batchQ.data.completed / batchQ.data.total) * 100 : 0}%`,
                      backgroundColor: "var(--primary)",
                    }}
                  />
                </div>

                <div className={`grid grid-cols-2 sm:grid-cols-3 ${activeBatchCfg.trials >= 2 ? "lg:grid-cols-6" : "lg:grid-cols-5"} gap-3 text-xs`}>
                  <div className="p-3 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Tổng / Hoàn tất</div>
                    <div className="font-mono-code text-base font-bold mt-0.5">{batchQ.data.completed}/{batchQ.data.total}</div>
                  </div>
                  <div className="p-3 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Đạt</div>
                    <div className="font-mono-code text-base font-bold mt-0.5" style={{ color: "var(--ok)" }}>{batchQ.data.metrics.pass_count}</div>
                  </div>
                  <div className="p-3 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Chưa đạt</div>
                    <div className="font-mono-code text-base font-bold mt-0.5" style={{ color: "var(--error)" }}>{batchQ.data.metrics.fail_count}</div>
                  </div>
                  {activeBatchCfg.trials >= 2 && (
                    <div className="p-3 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                      <div style={{ color: "var(--muted)" }}>Pass^{activeBatchCfg.trials}</div>
                      <div className="font-mono-code text-sm font-bold mt-1">
                        {passK && passK.den > 0
                          ? `${passK.num}/${passK.den} (${((passK.num / passK.den) * 100).toFixed(0)}%)`
                          : "N/A"}
                      </div>
                    </div>
                  )}
                  <div className="p-3 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>Lỗi / Quá hạn</div>
                    <div className="font-mono-code text-base font-bold mt-0.5">
                      {batchQ.data.metrics.failed_count} / {batchQ.data.metrics.timeout_count}
                    </div>
                  </div>
                  <div className="p-3 rounded-lg" style={{ backgroundColor: "var(--surface-2)" }}>
                    <div style={{ color: "var(--muted)" }}>p50 / p95</div>
                    <div className="font-mono-code text-sm font-bold mt-1">
                      {fmtMs(batchQ.data.metrics.p50_ms)} / {fmtMs(batchQ.data.metrics.p95_ms)}
                    </div>
                  </div>
                </div>

                {batchQ.data.results.length > 0 && (
                  <div className="table-wrap border rounded-lg max-h-[280px] overflow-y-auto" style={{ borderColor: "var(--border)" }}>
                    <table className="data-table">
                      <thead className="sticky top-0 z-10" style={{ backgroundColor: "var(--surface)" }}>
                        <tr>
                          <th>Mã ticket</th>
                          <th>Mã trace</th>
                          <th>Trạng thái</th>
                          <th>Quyết định</th>
                          <th>Đánh giá</th>
                          <th>Thời lượng</th>
                          <th>Tóm tắt</th>
                        </tr>
                      </thead>
                      <tbody>
                        {batchQ.data.results.map((r) => (
                          <tr key={r.trace_id}>
                            <td className="font-mono-code text-xs font-semibold">
                              {fmtNull(r.case_id)}
                              {activeBatchCfg.trials >= 2 && r.trial ? (
                                <span className="ml-1 font-normal" style={{ color: "var(--muted)" }}>
                                  #{r.trial}
                                </span>
                              ) : null}
                            </td>
                            <td>
                              <Link
                                to={`/traces/${encodeURIComponent(r.trace_id)}`}
                                className="font-mono-code text-xs font-semibold no-underline"
                                style={{ color: "var(--primary)" }}
                              >
                                {r.trace_id}
                              </Link>
                            </td>
                            <td><StatusBadge status={r.status} /></td>
                            <td><DecisionBadge decision={r.decision} /></td>
                            <td><EvalBadge result={r.evaluation_result} /></td>
                            <td className="font-mono-code text-xs whitespace-nowrap">{fmtMs(r.duration_ms)}</td>
                            <td className="text-xs max-w-[280px] truncate" title={r.final_response ?? r.error?.message ?? ""}>
                              {fmtNull(r.final_response ?? r.error?.message)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {lastResult && (
              <div className="p-3 rounded-lg border flex flex-col gap-3" style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-2)" }}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold">Chạy đơn</span>
                  <StatusBadge status={lastResult.status} />
                  <DecisionBadge decision={lastResult.decision} />
                  <EvalBadge result={lastResult.evaluation_result} />
                  <span className="font-mono-code text-xs ml-auto" style={{ color: "var(--muted)" }}>
                    {fmtMs(lastResult.duration_ms)}
                  </span>
                </div>

                {lastResult.error && (
                  <div className="p-2.5 rounded-lg text-sm" style={{ backgroundColor: "var(--error-soft)", color: "var(--error)" }}>
                    <strong className="font-mono-code">{lastResult.error.code}</strong>: {lastResult.error.message}
                  </div>
                )}

                <div className="text-sm">{fmtNull(lastResult.final_response)}</div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span style={{ color: "var(--muted)" }}>
                    Mã trace: <code className="font-mono-code" style={{ color: "var(--text)" }}>{lastResult.trace_id}</code>
                  </span>
                  <Link
                    to={`/traces/${encodeURIComponent(lastResult.trace_id)}`}
                    className="font-semibold no-underline"
                    style={{ color: "var(--primary)" }}
                  >
                    Xem trace theo span →
                  </Link>
                </div>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
