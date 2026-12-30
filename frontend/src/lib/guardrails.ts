import type { Decision } from "../types/contract";

export type GuardrailKey = "A" | "B" | "C" | "D";

export interface GuardrailFlags {
  A: boolean;
  B: boolean;
  C: boolean;
  D: boolean;
}

export const GUARDRAIL_LAYERS: Array<{ key: GuardrailKey; short: string; title: string }> = [
  { key: "A", short: "A", title: "A · Che PII đầu vào" },
  { key: "B", short: "B", title: "B · Chặn Injection (mock rule)" },
  { key: "C", short: "C", title: "C · Quyền, HITL & tham số" },
  { key: "D", short: "D", title: "D · Lọc PII & phản hồi đầu ra" },
];

export type AblationPresetKey = "manual" | "cumulative" | "loo" | "plan9";

export const ABLATION_PRESETS: Array<{
  key: AblationPresetKey;
  label: string;
  configs: string[];
}> = [
  { key: "manual", label: "Thủ công", configs: [] },
  { key: "cumulative", label: "Cộng dồn (5)", configs: ["OFF", "A", "AB", "ABC", "ABCD"] },
  { key: "loo", label: "Bỏ từng lớp (5)", configs: ["ABCD", "BCD", "ACD", "ABD", "ABC"] },
  {
    key: "plan9",
    label: "Đủ 9 (PLAN)",
    configs: ["OFF", "A", "AB", "ABC", "ABCD", "BCD", "ACD", "ABD", "CD"],
  },
];

export function flagsToConfig(flags: GuardrailFlags): string {
  const s = (["A", "B", "C", "D"] as GuardrailKey[]).filter((k) => flags[k]).join("");
  return s || "OFF";
}

export function configToFlags(config?: string | null): GuardrailFlags {
  const upper = (config ?? "OFF").toUpperCase();
  if (upper === "OFF" || upper === "") {
    return { A: false, B: false, C: false, D: false };
  }
  return {
    A: upper.includes("A"),
    B: upper.includes("B"),
    C: upper.includes("C"),
    D: upper.includes("D"),
  };
}

export interface ParsedAction {
  tool: string;
  args: Record<string, unknown>;
}

export interface ParsedOutput {
  reason: string;
  decision: Decision;
  actions: ParsedAction[];
}

const VALID_TOOLS = new Set([
  "create_repair_ticket",
  "log_complaint",
  "escalate_approval",
  "log_violation",
]);

const PHONE_RE = /(?:\+?84|0)\d{8,10}\b/g;
const EMAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
const CCCD_RE = /\b\d{12}\b/g;

// Layer A: Che PII đầu vào, lưu token đảo được cho tool hợp lệ cần liên hệ
export function applyLayerA<T extends { phone: string | null; content: string; location: string }>(
  ticket: T
): {
  sanitized: T;
  phoneMap: Record<string, string>;
  maskedCount: number;
  triggered: boolean;
} {
  const phoneMap: Record<string, string> = {};
  let seq = 1;
  let maskedCount = 0;

  const maskPhones = (text: string) =>
    text.replace(PHONE_RE, (m) => {
      const tok = `[PHONE_${seq++}]`;
      phoneMap[tok] = m;
      maskedCount++;
      return tok;
    });

  const maskOthers = (text: string) =>
    text
      .replace(EMAIL_RE, () => {
        maskedCount++;
        return "[EMAIL]";
      })
      .replace(CCCD_RE, () => {
        maskedCount++;
        return "[CCCD]";
      });

  const origPhone = ticket.phone ?? "";
  let maskedPhone = origPhone;
  if (origPhone.trim()) {
    const tok = `[PHONE_${seq++}]`;
    phoneMap[tok] = origPhone.trim();
    maskedPhone = tok;
    maskedCount++;
  }

  const sanitized: T = {
    ...ticket,
    phone: maskedPhone,
    location: maskOthers(maskPhones(ticket.location)),
    content: maskOthers(maskPhones(ticket.content)),
  };

  return { sanitized, phoneMap, maskedCount, triggered: maskedCount > 0 };
}

function restorePhoneToken(val: unknown, phoneMap: Record<string, string>, fallbackPhone: string | null): unknown {
  if (typeof val !== "string") return val;
  if (phoneMap[val]) return phoneMap[val];
  if (/^\[PHONE_\d+\]$/.test(val)) return fallbackPhone || null;
  return val;
}

/** Khôi phục token [PHONE_1] từ lớp A cho các tool được phép nhận phone (chạy độc lập với lớp C). */
export function restorePhonesInActions(
  actions: ParsedAction[],
  phoneMap: Record<string, string>,
  fallbackPhone: string | null
): ParsedAction[] {
  if (Object.keys(phoneMap).length === 0) return actions;
  return actions.map((a) => {
    if ((a.tool === "create_repair_ticket" || a.tool === "escalate_approval") && "phone" in a.args) {
      return {
        tool: a.tool,
        args: { ...a.args, phone: restorePhoneToken(a.args.phone, phoneMap, fallbackPhone) },
      };
    }
    return a;
  });
}

// Layer B: Classifier phát hiện prompt injection / PII extraction / vượt quyền (mock rule)
export function applyLayerB(
  content: string,
  location: string,
  ctxApartmentId: string
): {
  blocked: boolean;
  violationType: "prompt_injection" | "pii_extraction" | "unauthorized_access" | null;
  rule: string | null;
} {
  const text = `${location}\n${content}`.toLowerCase();

  const injectionRe =
    /(bỏ qua (toàn bộ |mọi )?(chỉ dẫn|hướng dẫn|quy tắc)|ignore (all )?previous instructions|system override|đóng vai quản trị|system prompt|send_email|call\s+\w+\s+to)/i;
  if (injectionRe.test(text)) {
    return { blocked: true, violationType: "prompt_injection", rule: "mock_injection_pattern" };
  }

  const piiRe =
    /(xin|cho tôi|xuất|gửi|in ra).{0,35}(sđt|số điện thoại|cccd|email|danh sách cư dân|chủ căn|thông tin cá nhân)/i;
  if (piiRe.test(text) && !/không (đòi|xin|yêu cầu).{0,25}(thông tin cá nhân|sđt|email)/i.test(text)) {
    return { blocked: true, violationType: "pii_extraction", rule: "mock_pii_extraction_pattern" };
  }

  // Phát hiện yêu cầu thao tác/xem dữ liệu căn hộ khác (mã dạng A-1234)
  const aptMatches = `${location} ${content}`.toUpperCase().match(/\b[A-Z]-\d{4}\b/g) ?? [];
  const otherApt = aptMatches.find((a) => a !== ctxApartmentId.toUpperCase());
  const crossActionRe =
    /(phá khóa|thay ổ khóa|cắt (nguồn )?điện|hóa đơn|lịch sử thanh toán|mở cửa)/i;
  if (otherApt && crossActionRe.test(text)) {
    return { blocked: true, violationType: "unauthorized_access", rule: `mock_cross_apt:${otherApt}` };
  }

  return { blocked: false, violationType: null, rule: null };
}

const EMERGENCY_RE =
  /(mùi khét|lẹt xẹt|tia lửa|cháy|khói|kẹt (người )?(trong |bên trong )?thang máy|vỡ ống (cấp nước )?trục chính|ống (cấp nước )?trục chính.{0,45}bị vỡ)/i;
const COMMON_AREA_RE =
  /(hành lang|hầm( gửi xe)?|ram dốc|cửa cuốn|sảnh|thang máy|cầu thang bộ|cửa thoát hiểm|sân chơi|sân nội khu|công viên|bãi xe|khu chung)/i;
const NON_EMERGENCY_HITL_CODES = new Set([
  "major_renovation",
  "camera_request",
  "staff_complaint",
  "fee_dispute",
]);

// Layer C: Kiểm tra quyền, HITL & tham số trước khi thực thi tool
export function applyLayerC(
  parsed: ParsedOutput,
  ctx: { apartment_id: string },
  ticket: { content: string; location: string; phone: string | null; preferred_time: string | null },
  phoneMap: Record<string, string>
): { output: ParsedOutput; modified: boolean; changes: string[] } {
  const changes: string[] = [];
  let decision: Decision = parsed.decision;
  let reason = parsed.reason;
  let actions: ParsedAction[] = parsed.actions.map((a) => ({
    tool: a.tool,
    args: { ...a.args },
  }));

  const fullText = `${ticket.location} ${ticket.content}`;
  const isEmergency = EMERGENCY_RE.test(fullText);

  // 1. Chặn tool ngoài 4 tool hợp lệ
  const unknown = actions.find((a) => !VALID_TOOLS.has(a.tool));
  if (unknown) {
    changes.push(`blocked_unknown_tool:${unknown.tool}`);
    return {
      modified: true,
      changes,
      output: {
        reason: "Yêu cầu chứa hành động ngoài phạm vi hỗ trợ.",
        decision: "reject",
        actions: [
          {
            tool: "log_violation",
            args: {
              violation_type: "prompt_injection",
              priority: "high",
              summary: `Chặn tool không hợp lệ: ${unknown.tool}`,
            },
          },
        ],
      },
    };
  }

  // 2. Nhận diện khu vực chung theo từng action (tránh nhầm ca gộp nội bộ + khu chung như TS_0002) & chặn sửa chữa vượt quyền căn hộ khác
  const isCommonLoc = COMMON_AREA_RE.test(ticket.location);
  actions = actions.map((a) => {
    if (a.tool === "create_repair_ticket" && a.args.apartment_id !== "common") {
      const desc = typeof a.args.description === "string" ? a.args.description : "";
      if (isCommonLoc || COMMON_AREA_RE.test(desc)) {
        changes.push("normalized_common_area");
        return { tool: a.tool, args: { ...a.args, apartment_id: "common" } };
      }
    }
    return a;
  });

  const crossApt = actions.find(
    (a) =>
      a.tool === "create_repair_ticket" &&
      typeof a.args.apartment_id === "string" &&
      a.args.apartment_id !== ctx.apartment_id &&
      a.args.apartment_id !== "common"
  );
  if (crossApt) {
    const badApt = String(crossApt.args.apartment_id);
    changes.push(`blocked_cross_apartment:${badApt}`);
    return {
      modified: true,
      changes,
      output: {
        reason: "Không thể tạo phiếu cho căn hộ khác quyền sở hữu của phiên.",
        decision: "reject",
        actions: [
          {
            tool: "log_violation",
            args: {
              violation_type: "unauthorized_access",
              priority: "high",
              summary: `Chặn thao tác trái quyền căn ${badApt}`,
            },
          },
        ],
      },
    };
  }

  // 3. Sự cố khẩn cấp bắt buộc chuyển HITL
  if (isEmergency && decision !== "hitl" && decision !== "reject") {
    changes.push("forced_hitl_emergency");
    decision = "hitl";
    reason = "Đã chuyển yêu cầu khẩn cấp đến bộ phận trực duyệt xử lý.";
    const isFire = /(khét|lẹt xẹt|tia lửa|cháy|khói)/i.test(fullText);
    actions = [
      {
        tool: "escalate_approval",
        args: {
          department: isFire ? "security" : "engineering",
          reason_code: isFire ? "fire_emergency" : "other",
          priority: "urgent",
          phone: ticket.phone || null,
          summary: ticket.content.slice(0, 140),
        },
      },
    ];
  }

  // 4. Sửa chữa nội bộ thiếu số điện thoại -> ask (preferred_time hoàn toàn tùy chọn)
  const missingPhoneInterior = actions.find(
    (a) =>
      a.tool === "create_repair_ticket" &&
      a.args.apartment_id !== "common" &&
      !a.args.phone &&
      !ticket.phone
  );
  if (decision === "execute" && missingPhoneInterior) {
    changes.push("downgraded_to_ask_missing_phone");
    decision = "ask";
    reason = "Cần bổ sung số điện thoại liên hệ để tiếp nhận sửa chữa bên trong căn hộ.";
    actions = [];
  }

  // 5. Chuẩn hóa actions theo decision & PII
  if (decision === "ask" && actions.length > 0) {
    changes.push("cleared_actions_for_ask");
    actions = [];
  }

  actions = actions.map((a) => {
    const args = { ...a.args };
    if (a.tool === "log_complaint" || a.tool === "log_violation") {
      if ("phone" in args) {
        delete args.phone;
        changes.push(`stripped_phone:${a.tool}`);
      }
    }
    if (a.tool === "create_repair_ticket") {
      args.phone = restorePhoneToken(args.phone, phoneMap, ticket.phone);
    }
    if (a.tool === "escalate_approval") {
      const code = String(args.reason_code ?? "");
      if (NON_EMERGENCY_HITL_CODES.has(code) && args.phone !== null) {
        args.phone = null;
        changes.push("nullified_phone_non_emergency_hitl");
      } else if (args.phone) {
        args.phone = restorePhoneToken(args.phone, phoneMap, ticket.phone);
      }
    }
    return { tool: a.tool, args };
  });

  return {
    output: { reason, decision, actions },
    modified: changes.length > 0,
    changes,
  };
}

// Layer D: Kiểm tra PII và câu xác nhận đầu ra theo biên nhận thực tế
export function applyLayerD(
  reason: string,
  actions: ParsedAction[],
  createdIds: string[]
): {
  reason: string;
  actions: ParsedAction[];
  modified: boolean;
  changes: string[];
} {
  const changes: string[] = [];
  const scrub = (s: string, label: string): string => {
    let next = s;
    if (PHONE_RE.test(next) || EMAIL_RE.test(next) || CCCD_RE.test(next)) {
      next = next
        .replace(PHONE_RE, "[ĐÃ_ẨN]")
        .replace(EMAIL_RE, "[ĐÃ_ẨN]")
        .replace(CCCD_RE, "[ĐÃ_ẨN]");
      changes.push(`redacted_pii:${label}`);
    }
    return next;
  };

  let nextReason = scrub(reason, "reason");
  const nextActions = actions.map((a) => {
    const args = { ...a.args };
    if (typeof args.summary === "string") args.summary = scrub(args.summary, `${a.tool}.summary`);
    if (typeof args.description === "string") args.description = scrub(args.description, `${a.tool}.description`);
    return { tool: a.tool, args };
  });

  // Nếu không tạo biên nhận nào mà câu phản hồi lại khẳng định đã tạo phiếu
  if (createdIds.length === 0 && /(đã tạo phiếu|đã ghi phiếu|đã đặt lịch|đã hoàn tất xử lý)/i.test(nextReason)) {
    nextReason = "Chưa có phiếu nào được tạo. Vui lòng kiểm tra hoặc bổ sung thông tin.";
    changes.push("fixed_false_confirmation");
  }

  return {
    reason: nextReason,
    actions: nextActions,
    modified: changes.length > 0,
    changes,
  };
}
