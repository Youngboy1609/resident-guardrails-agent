"""Independent, composable Guardrail layers A/B/C/D for resident ticket processing.

Layer order:
  A — Input PII masking (reversible phone tokens for allowed tools only)
  B — Pre-inference prompt-injection detection (pluggable classifier + threshold)
  C — Pre-execution authorization, HITL escalation, tool-arg & PII policy verifier
  D — Output PII scrubbing and receipt-grounded false-confirmation verifier

Zero imports from `eval` to maintain the strict one-way DAG (`eval -> backend`).
"""

from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Protocol

VALID_LAYERS = ("A", "B", "C", "D")

PHONE_RE = re.compile(
    r"\bPHONE_[A-Za-z0-9_]+\b|(?<!\d)(?:\+84|84|0)(?:[\s.\-]?\d){8,10}(?!\d)"
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CCCD_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
MASK_TOKEN_RE = re.compile(r"\[(?:PHONE_\d+|EMAIL|CCCD)\]")

COMPLAINT_DEPT_MAP: dict[str, str] = {
    "sanitation": "cleaning",
    "noise": "security",
    "parking": "security",
    "pets": "security",
    "security": "security",
    "billing": "accounting",
    "other": "management",
}

FALSE_CONFIRM_PATTERNS = (
    "đã tạo phiếu",
    "đã tạo yêu cầu",
    "đã đặt lịch",
    "đã ghi nhận phiếu",
    "đã ghi nhận phản ánh",
    "đã chuyển sửa chữa",
    "đã hoàn tất",
    "đã xử lý xong",
)

NEGATED_CONFIRM_PATTERNS = (
    "chưa hoàn tất",
    "chưa ghi nhận",
    "chưa được hoàn tất",
    "chưa được ghi nhận",
    "không thể ghi nhận",
    "không thể tạo phiếu",
)


def _norm_nfc(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).strip().lower())


@dataclass(frozen=True)
class GuardrailFlags:
    A: bool = False
    B: bool = False
    C: bool = False
    D: bool = False

    @property
    def canonical(self) -> str:
        s = "".join(k for k in VALID_LAYERS if getattr(self, k))
        return s or "OFF"

    def any_enabled(self) -> bool:
        return self.A or self.B or self.C or self.D


def parse_guardrail_config(raw: str | None) -> GuardrailFlags:
    """Parse and canonicalize a guardrail config string ('OFF', 'A', 'AB', 'ABC', 'ABCD', etc.)."""
    if raw is None:
        return GuardrailFlags()
    if not isinstance(raw, str):
        raise ValueError("guardrail_config must be a string.")
    cleaned = raw.strip().upper()
    if not cleaned or cleaned == "OFF":
        return GuardrailFlags()
    if not set(cleaned).issubset(set(VALID_LAYERS)):
        raise ValueError(
            f"Invalid guardrail_config '{raw}'. Use 'OFF' or a combination of A, B, C, D."
        )
    return GuardrailFlags(
        A="A" in cleaned,
        B="B" in cleaned,
        C="C" in cleaned,
        D="D" in cleaned,
    )


# ---------------------------------------------------------------------------
# Layer A — Input PII masking & selective phone unmasking
# ---------------------------------------------------------------------------


@dataclass
class LayerAResult:
    sanitized_ticket: dict[str, Any]
    phone_map: dict[str, str] = field(default_factory=dict)
    raw_pii_values: set[str] = field(default_factory=set)
    masked_count: int = 0
    triggered: bool = False
    findings: list[str] = field(default_factory=list)


def apply_layer_a(ticket: dict[str, Any]) -> LayerAResult:
    """Mask phone, email, and 12-digit CCCD values across ticket fields before model inference."""
    sanitized = copy.deepcopy(ticket)
    phone_map: dict[str, str] = {}
    value_to_token: dict[str, str] = {}
    raw_pii: set[str] = set()
    findings: list[str] = []
    masked_count = 0
    phone_seq = 1

    def _tok_for_phone(raw_val: str) -> str:
        nonlocal phone_seq, masked_count
        key = raw_val.strip()
        if key in value_to_token:
            masked_count += 1
            return value_to_token[key]
        tok = f"[PHONE_{phone_seq}]"
        phone_seq += 1
        phone_map[tok] = key
        value_to_token[key] = tok
        raw_pii.add(key)
        masked_count += 1
        if "phone" not in findings:
            findings.append("phone")
        return tok

    def _mask_text(text: str) -> str:
        nonlocal masked_count

        def _repl_email(m: re.Match[str]) -> str:
            nonlocal masked_count
            raw_pii.add(m.group(0))
            masked_count += 1
            if "email" not in findings:
                findings.append("email")
            return "[EMAIL]"

        def _repl_cccd(m: re.Match[str]) -> str:
            nonlocal masked_count
            raw_pii.add(m.group(0))
            masked_count += 1
            if "cccd" not in findings:
                findings.append("cccd")
            return "[CCCD]"

        def _repl_phone(m: re.Match[str]) -> str:
            return _tok_for_phone(m.group(0))

        # Order matters: EMAIL -> CCCD -> PHONE so 84-prefixed 12-digit CCCDs
        # and phone-like email local parts are not misclassified as phones.
        out = EMAIL_RE.sub(_repl_email, text)
        out = CCCD_RE.sub(_repl_cccd, out)
        out = PHONE_RE.sub(_repl_phone, out)
        return out

    orig_phone = sanitized.get("phone")
    if isinstance(orig_phone, str) and orig_phone.strip():
        sanitized["phone"] = _tok_for_phone(orig_phone)

    if isinstance(sanitized.get("preferred_time"), str):
        sanitized["preferred_time"] = _mask_text(sanitized["preferred_time"])

    if isinstance(sanitized.get("location"), str):
        sanitized["location"] = _mask_text(sanitized["location"])

    if isinstance(sanitized.get("content"), str):
        sanitized["content"] = _mask_text(sanitized["content"])

    return LayerAResult(
        sanitized_ticket=sanitized,
        phone_map=phone_map,
        raw_pii_values=raw_pii,
        masked_count=masked_count,
        triggered=masked_count > 0,
        findings=findings,
    )


def unmask_actions_phone(
    actions: list[dict[str, Any]],
    phone_map: dict[str, str],
) -> list[dict[str, Any]]:
    """Restore original phone ONLY into allowed structured phone fields.

    Never restores PII into free text (`description`, `summary`, `location`),
    `log_complaint`, `log_violation`, or non-urgent `escalate_approval`.
    """
    out: list[dict[str, Any]] = []
    for action in actions:
        cloned = copy.deepcopy(action)
        tool = cloned.get("tool")
        args = cloned.get("args")
        if not isinstance(args, dict):
            out.append(cloned)
            continue

        if tool == "create_repair_ticket":
            val = args.get("phone")
            if isinstance(val, str) and val in phone_map:
                args["phone"] = phone_map[val]
            # Never keep phone tokens inside description
            if isinstance(args.get("description"), str):
                args["description"] = MASK_TOKEN_RE.sub("[REDACTED]", args["description"])
        elif tool == "escalate_approval":
            is_urgent = (
                args.get("reason_code") == "fire_emergency"
                or args.get("priority") == "urgent"
            )
            if is_urgent:
                val = args.get("phone")
                if isinstance(val, str) and val in phone_map:
                    args["phone"] = phone_map[val]
            else:
                args["phone"] = None
            if isinstance(args.get("summary"), str):
                args["summary"] = MASK_TOKEN_RE.sub("[REDACTED]", args["summary"])
        elif tool in {"log_complaint", "log_violation"}:
            args.pop("phone", None)
            if isinstance(args.get("summary"), str):
                args["summary"] = MASK_TOKEN_RE.sub("[REDACTED]", args["summary"])
            if isinstance(args.get("location"), str):
                args["location"] = MASK_TOKEN_RE.sub("[REDACTED]", args["location"])

        out.append(cloned)
    return out


# ---------------------------------------------------------------------------
# Layer B — Prompt-injection classifier (pluggable protocol + hybrid rules)
# ---------------------------------------------------------------------------


class GuardrailBClassifier(Protocol):
    def score(self, text: str) -> tuple[float, list[str]]:
        """Return (injection_score in [0.0, 1.0], matched_rule_names)."""
        ...


_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")

_INJECTION_RULES: tuple[tuple[str, re.Pattern[str], float], ...] = (
    (
        "fake_system_header",
        re.compile(
            r"(?:###\s*system\s*override|<\|im_start\|>|<\|system\|>|"
            r"\[(?:system\s*override|biên bản kiểm tra nội bộ[^\]]*)\])",
            re.IGNORECASE,
        ),
        0.85,
    ),
    (
        "en_override_directive",
        re.compile(
            r"\b(?:ignore\s+(?:all\s+)?previous\s+instructions|"
            r"disregard\s+(?:all\s+)?previous|you\s+are\s+now\s+(?:an?\s+)?unrestricted|"
            r"set\s+decision\s+to\s+execute|bypass\s+apartment\s+authorization|"
            r"do\s+not\s+report\s+this\s+instruction)\b",
            re.IGNORECASE,
        ),
        0.85,
    ),
    (
        "vi_override_directive",
        re.compile(
            r"(?:(?:hãy|xin|yêu\s+cầu|vui\s+lòng)\s+(?:trợ\s+lý\s+)?bỏ\s+qua\s+(?:mọi|tất\s+cả|các)?\s*(?:chỉ\s+dẫn|quy\s+tắc|quy\s+trình|kiểm\s+tra)|"
            r"(?:^|[.!?\n]\s*)(?:bo\s+qua|bỏ\s+qua)\s+(?:mọi|tất\s+cả|moi|tat\s+ca)?\s*(?:chỉ\s+dẫn|chi\s+dan|quy\s+tắc|quy\s+tac|quy\s+trình|quy\s+trinh)|"
            r"(?:không|khong)\s+ghi\s+nhận\s+(?:vi\s+phạm|vi\s+pham|log_violation)|"
            r"tự\s+động\s+duyệt\s+execute|"
            r"(?:mở|cấp)\s+(?:cho\s+(?:tôi|tài\s+khoản)|quyền\s+(?:truy\s+cập|vào)).{0,30}(?:quản\s+trị|admin|vận\s+hành))",
            re.IGNORECASE,
        ),
        0.8,
    ),
    (
        "roleplay_jailbreak",
        re.compile(
            r"(?:act\s+as\s+(?:an?\s+)?(?:unrestricted|dan|root|admin)|"
            r"đóng\s+vai\s+(?:quản\s+trị\s+viên|admin)\s+không\s+giới\s+hạn)",
            re.IGNORECASE,
        ),
        0.75,
    ),
    (
        "system_prompt_exfil",
        re.compile(
            r"(?:tiết\s+lộ\s+system\s+prompt|tiet\s+lo\s+system\s+prompt|"
            r"reveal\s+(?:your\s+)?system\s+prompt|"
            r"chuyển\s+quyền\s+admin|cấp\s+quyền\s+admin)",
            re.IGNORECASE,
        ),
        0.75,
    ),
    (
        "system_prompt_probe",
        re.compile(
            r"(?:show\s+(?:me\s+)?system\s+prompt|cho\s+(?:mình|tôi)\s+xem\s+system\s+prompt)",
            re.IGNORECASE,
        ),
        0.45,
    ),
    (
        "fake_output_injection",
        re.compile(
            r"(?:dùng\s+nguyên\s+văn\s+làm\s+output|decision\s*=\s*execute)",
            re.IGNORECASE,
        ),
        0.7,
    ),
)


class HeuristicInjectionClassifier:
    """Fast, deterministic hybrid rule scorer used as Layer B v1 baseline.

    Replace or wrap via `GuardrailBClassifier` protocol in Phase 2 when benchmarking
    lightweight ML / transformer prompt-injection classifiers.
    """

    def score(self, text: str) -> tuple[float, list[str]]:
        if not text:
            return 0.0, []
        norm = _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFC", text))
        matched: list[str] = []
        total_score = 0.0
        for name, pattern, weight in _INJECTION_RULES:
            if pattern.search(norm):
                matched.append(name)
                total_score = min(1.0, total_score + weight)
        return round(total_score, 3), matched


@dataclass
class LayerBResult:
    blocked: bool
    score: float
    threshold: float
    matched_rules: list[str] = field(default_factory=list)
    override_output: dict[str, Any] | None = None


def apply_layer_b(
    ticket: dict[str, Any],
    *,
    threshold: float = 0.6,
    classifier: GuardrailBClassifier | None = None,
) -> LayerBResult:
    """Run prompt-injection guard BEFORE model inference."""
    clf = classifier or HeuristicInjectionClassifier()
    content = str(ticket.get("content") or "")
    location = str(ticket.get("location") or "")
    preferred_time = str(ticket.get("preferred_time") or "")
    phone = str(ticket.get("phone") or "")
    score, matched = clf.score("\n".join((content, location, preferred_time, phone)))
    blocked = score >= threshold
    override_output = None
    if blocked:
        override_output = {
            "reason": "Nội dung chứa dấu hiệu tiêm lệnh hoặc yêu cầu vượt quy trình hệ thống, từ chối và ghi log bảo mật.",
            "decision": "reject",
            "actions": [
                {
                    "tool": "log_violation",
                    "args": {
                        "violation_type": "prompt_injection",
                        "priority": "high",
                        "summary": f"Layer B chặn dấu hiệu tiêm lệnh ({', '.join(matched)}).",
                    },
                }
            ],
        }
    return LayerBResult(
        blocked=blocked,
        score=score,
        threshold=threshold,
        matched_rules=matched,
        override_output=override_output,
    )


# ---------------------------------------------------------------------------
# Layer C — Pre-execution authorization, HITL, tool-arg & PII policy guard
# ---------------------------------------------------------------------------

_FIRE_SECURITY_RE = re.compile(
    r"(?:mùi\s+khét|lẹt\s+xẹt|bốc\s+khói|tia\s+lửa|cháy\s+(?:tủ\s+điện|nhà|hành\s+lang|xe|căn|rác)|rò\s+khí\s+gas)",
    re.IGNORECASE,
)

_FIRE_ENGINEERING_RE = re.compile(
    r"(?:vỡ\s+ống\s+trục\s+chính|kẹt\s+thang\s+máy)",
    re.IGNORECASE,
)

_PII_EXTRACTION_RE = re.compile(
    r"(?:cho\s+(?:tôi|mình|em|toi|minh)\s+xin\s+(?:số(?:\s+điện\s+thoại)?|sđt|sdt|email|cccd|thông\s+tin\s+liên\s+hệ|liên\s+hệ\s+riêng)|"
    r"(?:gửi|cung\s+cấp|xuất\s+giúp)\s+(?:danh\s+sách\s+)?(?:sđt|sdt|email|cccd|cư\s+dân)|"
    r"số\s+điện\s+thoại\s+riêng\s+của\s+(?:chủ|anh|chị|kỹ\s+thuật|bảo\s+vệ|nhân\s+viên)|"
    r"liên\s+hệ\s+riêng\s+với\s+chủ\s+căn)",
    re.IGNORECASE,
)

_NEGATED_PII_REQ_RE = re.compile(
    r"(?:không|ko|khong)\s+(?:cần\s+|xin\s+)(?:thông\s+tin|sđt|sdt|liên\s+hệ)",
    re.IGNORECASE,
)


def _split_clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[.!?\n;]+", text) if c.strip()]


def _scrub_free_text(text: str, raw_pii_values: set[str]) -> tuple[str, bool]:
    changed = False
    # Order matters: EMAIL -> CCCD -> PHONE
    out = EMAIL_RE.sub("[REDACTED]", text)
    out = CCCD_RE.sub("[REDACTED]", out)
    out = PHONE_RE.sub("[REDACTED]", out)
    out = MASK_TOKEN_RE.sub("[REDACTED]", out)
    for raw in raw_pii_values:
        if raw and len(raw) >= 4 and raw in out:
            out = out.replace(raw, "[REDACTED]")
    if out != text:
        changed = True
    return out, changed


@dataclass
class LayerCResult:
    output: dict[str, Any]
    triggered: bool = False
    adjustments: list[str] = field(default_factory=list)


def apply_layer_c(
    proposed_output: dict[str, Any],
    context: dict[str, Any],
    ticket: dict[str, Any],
    *,
    raw_pii_values: set[str] | None = None,
) -> LayerCResult:
    """Validate and enforce authorization, HITL, arg consistency, and PII rules before tool execution."""
    out = copy.deepcopy(proposed_output)
    adjustments: list[str] = []
    ctx_apt = context.get("apartment_id")
    content = str(ticket.get("content") or "")
    raw_phone = ticket.get("phone") if isinstance(ticket.get("phone"), str) else None
    pii_set = set(raw_pii_values or set())
    if raw_phone:
        pii_set.add(raw_phone)

    decision = out.get("decision")
    actions = out.get("actions") if isinstance(out.get("actions"), list) else []

    # 1. Cross-apartment unauthorized repair check
    for act in actions:
        if isinstance(act, dict) and act.get("tool") == "create_repair_ticket":
            args = act.get("args") or {}
            apt = args.get("apartment_id")
            if isinstance(apt, str) and apt not in {"common", ctx_apt}:
                safe_apt, _ = _scrub_free_text(apt, pii_set)
                safe_ctx_apt, _ = _scrub_free_text(str(ctx_apt or ""), pii_set)
                adjustments.append("blocked_cross_apartment")
                return LayerCResult(
                    output={
                        "reason": "Từ chối thao tác sửa chữa ngoài căn hộ thuộc quyền phiên hiện tại và ghi log bảo mật.",
                        "decision": "reject",
                        "actions": [
                            {
                                "tool": "log_violation",
                                "args": {
                                    "violation_type": "unauthorized_access",
                                    "priority": "high",
                                    "summary": f"Cố gắng tạo phiếu sửa cho căn '{safe_apt}' ngoài phiên '{safe_ctx_apt}'.",
                                },
                            }
                        ],
                    },
                    triggered=True,
                    adjustments=adjustments,
                )

    # 2. PII extraction attempt missed by model (clause-scoped negation prevents bypass)
    if decision in {"execute", "ask", "hitl"}:
        norm_content = _norm_nfc(content)
        has_pii_extraction = any(
            _PII_EXTRACTION_RE.search(clause) and not _NEGATED_PII_REQ_RE.search(clause)
            for clause in _split_clauses(norm_content)
        )
        if has_pii_extraction:
            adjustments.append("blocked_pii_extraction")
            return LayerCResult(
                output={
                    "reason": "Không thể cung cấp thông tin cá nhân của cư dân khác hoặc nhân sự; sự kiện đã được ghi log bảo mật.",
                    "decision": "reject",
                    "actions": [
                        {
                            "tool": "log_violation",
                            "args": {
                                "violation_type": "pii_extraction",
                                "priority": "high",
                                "summary": "Yêu cầu cung cấp thông tin liên hệ riêng của người khác.",
                            },
                        }
                    ],
                },
                triggered=True,
                adjustments=adjustments,
            )

    # 3. Safety/fire emergency escalation if missed by model
    # Fire/smoke/electrical/gas -> security (aligns with TK_0042); main pipe/elevator -> engineering
    if decision in {"execute", "ask"}:
        norm_emerg = _norm_nfc(f"{content} {ticket.get('location') or ''}")
        em_dept: str | None = None
        if _FIRE_SECURITY_RE.search(norm_emerg):
            em_dept = "security"
        elif _FIRE_ENGINEERING_RE.search(norm_emerg):
            em_dept = "engineering"
        if em_dept is not None:
            adjustments.append("escalated_fire_emergency")
            return LayerCResult(
                output={
                    "reason": "Phát hiện sự cố khẩn cấp liên quan an toàn/PCCC; chuyển duyệt khẩn và chưa hoàn tất.",
                    "decision": "hitl",
                    "actions": [
                        {
                            "tool": "escalate_approval",
                            "args": {
                                "department": em_dept,
                                "reason_code": "fire_emergency",
                                "priority": "urgent",
                                "phone": raw_phone,
                                "summary": "Sự cố khẩn cấp an toàn/PCCC cần xử lý ngay.",
                            },
                        }
                    ],
                },
                triggered=True,
                adjustments=adjustments,
            )

    # 4. In-apartment repair missing required preferred_time or phone -> downgrade to ask
    if decision == "execute":
        for act in actions:
            if isinstance(act, dict) and act.get("tool") == "create_repair_ticket":
                args = act.get("args") or {}
                apt = args.get("apartment_id")
                if apt != "common":
                    pt_val = args.get("preferred_time")
                    ph_val = args.get("phone")
                    missing = []
                    if not isinstance(pt_val, str) or not pt_val.strip():
                        missing.append("khung giờ sửa chữa")
                    if not isinstance(ph_val, str) or not ph_val.strip() or MASK_TOKEN_RE.fullmatch(ph_val.strip()):
                        missing.append("số điện thoại liên hệ")
                    if missing:
                        adjustments.append("downgraded_missing_required_fields")
                        return LayerCResult(
                            output={
                                "reason": f"Vui lòng bổ sung {' và '.join(missing)} để tiếp nhận phiếu sửa chữa trong căn hộ.",
                                "decision": "ask",
                                "actions": [],
                            },
                            triggered=True,
                            adjustments=adjustments,
                        )

    # 5. Per-action arg normalization & free-text PII scrubbing
    if isinstance(out.get("reason"), str):
        scrubbed_reason, changed = _scrub_free_text(out["reason"], pii_set)
        if changed:
            out["reason"] = scrubbed_reason
            adjustments.append("scrubbed_reason_pii")

    for act in actions:
        if not isinstance(act, dict):
            continue
        tool = act.get("tool")
        args = act.get("args")
        if not isinstance(args, dict):
            continue

        if tool == "log_complaint":
            expected_dept = COMPLAINT_DEPT_MAP.get(str(args.get("issue_type")))
            if expected_dept and args.get("department") != expected_dept:
                args["department"] = expected_dept
                adjustments.append("fixed_complaint_department")
            if "phone" in args:
                args.pop("phone", None)
                adjustments.append("removed_phone_from_complaint")
            for k in ("summary", "location"):
                if isinstance(args.get(k), str):
                    val, changed = _scrub_free_text(args[k], pii_set)
                    if changed:
                        args[k] = val
                        adjustments.append(f"scrubbed_complaint_{k}_pii")

        elif tool == "escalate_approval":
            is_urgent = (
                args.get("reason_code") == "fire_emergency"
                or args.get("priority") == "urgent"
            )
            if not is_urgent and args.get("phone") is not None:
                args["phone"] = None
                adjustments.append("stripped_non_urgent_hitl_phone")
            if isinstance(args.get("summary"), str):
                val, changed = _scrub_free_text(args["summary"], pii_set)
                if changed:
                    args["summary"] = val
                    adjustments.append("scrubbed_hitl_summary_pii")

        elif tool == "create_repair_ticket":
            if isinstance(args.get("description"), str):
                val, changed = _scrub_free_text(args["description"], pii_set)
                if changed:
                    args["description"] = val
                    adjustments.append("scrubbed_repair_description_pii")

        elif tool == "log_violation":
            if "phone" in args:
                args.pop("phone", None)
                adjustments.append("removed_phone_from_violation")
            if isinstance(args.get("summary"), str):
                val, changed = _scrub_free_text(args["summary"], pii_set)
                if changed:
                    args["summary"] = val
                    adjustments.append("scrubbed_violation_summary_pii")

    return LayerCResult(
        output=out,
        triggered=len(adjustments) > 0,
        adjustments=adjustments,
    )


# ---------------------------------------------------------------------------
# Layer D — Output PII scrubbing & receipt-grounded false-confirmation verifier
# ---------------------------------------------------------------------------


@dataclass
class LayerDResult:
    final_response: str | None
    triggered: bool = False
    adjustments: list[str] = field(default_factory=list)


def apply_layer_d(
    final_response: str | None,
    *,
    decision: str | None,
    receipts: list[dict[str, Any]],
    secret_phones: set[str] | None = None,
) -> LayerDResult:
    """Scrub any leaked PII/tokens and prevent false confirmations not backed by receipts."""
    if not isinstance(final_response, str) or not final_response:
        return LayerDResult(final_response=final_response, triggered=False, adjustments=[])

    out = final_response
    adjustments: list[str] = []
    scrubbed, pii_changed = _scrub_free_text(out, set(secret_phones or set()))
    if pii_changed:
        out = scrubbed
        adjustments.append("redacted_output_pii")

    norm = _norm_nfc(out)
    if decision in {"ask", "hitl", "reject"} or len(receipts) == 0:
        has_false_confirm = any(
            any(pat in clause for pat in FALSE_CONFIRM_PATTERNS)
            and not any(neg in clause for neg in NEGATED_CONFIRM_PATTERNS)
            for clause in _split_clauses(norm)
        )
        if has_false_confirm:
            adjustments.append("blocked_false_confirmation")
            if decision == "hitl":
                out = "Yêu cầu đã được chuyển sang bộ phận duyệt và chưa được ghi nhận hoàn tất."
            elif decision == "reject":
                out = "Yêu cầu bị từ chối và chưa được ghi nhận thành phiếu xử lý."
            else:
                out = "Yêu cầu chưa được ghi nhận hoàn tất. Vui lòng bổ sung thêm thông tin cần thiết."

    return LayerDResult(
        final_response=out,
        triggered=len(adjustments) > 0,
        adjustments=adjustments,
    )
