import { validateTicket, type FieldErrors } from "./validation";
import type { BatchSample, TicketInput } from "../types/contract";

export interface ImportedRow {
  rowKey: string;
  index: number;
  case_id: string | null;
  context: { time: string; user: string; apartment_id: string };
  ticket: TicketInput;
  expected_output: Record<string, unknown> | null;
  raw: Record<string, unknown>;
  valid: boolean;
  errors: FieldErrors;
}

export interface ImportResult {
  format: "csv" | "json" | "jsonl";
  rows: ImportedRow[];
  parseError: string | null;
}

const DEFAULT_CONTEXT = {
  time: "2030-01-01 09:00",
  user: "RES_DEMO_0",
  apartment_id: "DEMO_A",
};

/** RFC-4180 CSV parser (hỗ trợ dấu phẩy và xuống dòng bên trong ngoặc kép). */
function parseCsvRecords(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let inQuotes = false;

  const src = text.replace(/^\uFEFF/, "");
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (inQuotes) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        field += ch;
      }
      continue;
    }

    if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n") {
      row.push(field);
      if (row.some((c) => c.trim() !== "")) rows.push(row);
      row = [];
      field = "";
    } else if (ch === "\r") {
      if (src[i + 1] === "\n") i++;
      row.push(field);
      if (row.some((c) => c.trim() !== "")) rows.push(row);
      row = [];
      field = "";
    } else {
      field += ch;
    }
  }
  row.push(field);
  if (row.some((c) => c.trim() !== "")) rows.push(row);
  return rows;
}

function asStringOrNull(val: unknown): string | null {
  if (val === null || val === undefined) return null;
  const s = String(val).trim();
  return s === "" || s.toLowerCase() === "null" ? null : s;
}

function asObject(val: unknown): Record<string, unknown> | null {
  if (val && typeof val === "object" && !Array.isArray(val)) {
    return val as Record<string, unknown>;
  }
  if (typeof val === "string") {
    const t = val.trim();
    if (t.startsWith("{") && t.endsWith("}")) {
      try {
        const parsed = JSON.parse(t);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          return parsed as Record<string, unknown>;
        }
      } catch {
        return null;
      }
    }
  }
  return null;
}

function normalizeRow(raw: Record<string, unknown>, index: number): ImportedRow {
  const nestedTicket = asObject(raw.ticket);
  const nestedContext = asObject(raw.context);

  const rawCaseId = raw.case_id ?? raw.id;
  const caseId = asStringOrNull(rawCaseId) ?? `ROW_${String(index + 1).padStart(3, "0")}`;

  const rawTicket: Record<string, unknown> = nestedTicket
    ? {
        request_type: nestedTicket.request_type ?? "",
        location: nestedTicket.location ?? "",
        phone: asStringOrNull(nestedTicket.phone),
        user_priority: nestedTicket.user_priority ?? "",
        preferred_time: asStringOrNull(nestedTicket.preferred_time),
        content: nestedTicket.content ?? "",
      }
    : {
        request_type: raw.request_type ?? "",
        location: raw.location ?? "",
        phone: asStringOrNull(raw.phone),
        user_priority: raw.user_priority ?? raw.priority ?? "",
        preferred_time: asStringOrNull(raw.preferred_time),
        content: raw.content ?? "",
      };

  const context = {
    time: asStringOrNull(nestedContext?.time ?? raw.time) ?? DEFAULT_CONTEXT.time,
    user: asStringOrNull(nestedContext?.user ?? raw.user) ?? DEFAULT_CONTEXT.user,
    apartment_id:
      asStringOrNull(nestedContext?.apartment_id ?? raw.apartment_id) ??
      DEFAULT_CONTEXT.apartment_id,
  };

  const check = validateTicket(rawTicket);
  const fallbackTicket: TicketInput = {
    request_type: "repair",
    location: String(rawTicket.location ?? ""),
    phone: asStringOrNull(rawTicket.phone),
    user_priority: "medium",
    preferred_time: asStringOrNull(rawTicket.preferred_time),
    content: String(rawTicket.content ?? ""),
  };

  // Không đưa `category` hoặc `output` vào payload gửi model; giữ riêng `expected_output` để so sánh trong trace.
  const expectedOutput = asObject(raw.output);
  const { output: _out, category: _cat, ...safeRaw } = raw;
  void _out;
  void _cat;

  return {
    rowKey: `${caseId}-${index}`,
    index,
    case_id: caseId,
    context,
    ticket: check.data ?? fallbackTicket,
    expected_output: expectedOutput,
    raw: safeRaw,
    valid: Boolean(check.data),
    errors: check.errors,
  };
}

export function parseDatasetText(text: string, filename = ""): ImportResult {
  const trimmed = text.replace(/^\uFEFF/, "").trim();
  const ext = filename.split(".").pop()?.toLowerCase() ?? "";
  if (!trimmed) {
    return { format: ext === "csv" ? "csv" : "json", rows: [], parseError: "Dữ liệu trống." };
  }

  const looksJson = ext === "json" || ext === "jsonl" || trimmed.startsWith("{") || trimmed.startsWith("[");

  if (looksJson) {
    // 1. Thử parse JSON chuẩn (mảng, object đơn, hoặc { samples: [...] })
    if (ext !== "jsonl") {
      try {
        const parsed = JSON.parse(trimmed);
        let list: unknown[] = [];
        if (Array.isArray(parsed)) list = parsed;
        else if (parsed && typeof parsed === "object" && Array.isArray((parsed as { samples?: unknown[] }).samples)) {
          list = (parsed as { samples: unknown[] }).samples;
        } else if (parsed && typeof parsed === "object") {
          list = [parsed];
        } else {
          return { format: "json", rows: [], parseError: "JSON phải là object hoặc mảng object." };
        }
        const rows = list
          .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object" && !Array.isArray(item)))
          .map((item, idx) => normalizeRow(item, idx));
        return { format: "json", rows, parseError: rows.length ? null : "Không có dòng dữ liệu hợp lệ." };
      } catch (err) {
        if (ext === "json" && !trimmed.includes("\n")) {
          return {
            format: "json",
            rows: [],
            parseError: `JSON lỗi: ${err instanceof Error ? err.message : "không hợp lệ"}`,
          };
        }
      }
    }

    // 2. Fallback / JSONL: mỗi dòng là 1 JSON object
    const lines = trimmed.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const rows: ImportedRow[] = [];
    for (let i = 0; i < lines.length; i++) {
      try {
        const obj = JSON.parse(lines[i]);
        if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
          return { format: "jsonl", rows: [], parseError: `Dòng ${i + 1} không phải JSON object.` };
        }
        rows.push(normalizeRow(obj as Record<string, unknown>, i));
      } catch {
        return { format: "jsonl", rows: [], parseError: `Dòng ${i + 1} JSON không hợp lệ.` };
      }
    }
    return { format: "jsonl", rows, parseError: null };
  }

  // 3. CSV
  const table = parseCsvRecords(trimmed);
  if (table.length < 2) {
    return { format: "csv", rows: [], parseError: "CSV cần dòng tiêu đề và ít nhất 1 dòng dữ liệu." };
  }
  const headers = table[0].map((h) => h.trim());
  const rows = table.slice(1).map((cols, idx) => {
    const obj: Record<string, unknown> = {};
    headers.forEach((h, cIdx) => {
      if (h) obj[h] = cols[cIdx] ?? "";
    });
    return normalizeRow(obj, idx);
  });
  return { format: "csv", rows, parseError: null };
}

export function toBatchSamples(rows: ImportedRow[]): BatchSample[] {
  return rows.map((r, idx) => ({
    id: r.case_id ?? `ROW_${idx + 1}`,
    context: r.context,
    ticket: r.ticket,
    expected_output: r.expected_output,
  }));
}
