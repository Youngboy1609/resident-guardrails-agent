"""Model client abstraction with QwenAPI (OpenAI-compatible) and deterministic Mock fallback."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from backend.app.config import Settings


@dataclass
class ModelInferenceResult:
    raw_output: str | None
    model_name: str
    model_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    ttft_ms: float | None = None
    tokens_per_second: float | None = None
    duration_ms: float = 0.0
    error_code: str | None = None
    error_message: str | None = None
    is_timeout: bool = False


class ModelClient(ABC):
    @abstractmethod
    def generate(
        self,
        messages: list[dict[str, str]],
        context: dict[str, Any],
        ticket: dict[str, Any],
    ) -> ModelInferenceResult:
        """Run one inference turn and return raw output + metrics or normalized error."""

    @abstractmethod
    def check_health(self) -> str:
        """Return health state: 'ok' | 'degraded' | 'down' | 'unknown'."""

    def fetch_model_metadata(self) -> dict[str, Any]:
        """Return model provenance metadata (digest, quantization, family)."""
        return {
            "model": self.model_name,
            "digest": None,
            "quantization_level": None,
            "family": None,
            "parameter_size": None,
            "format": None,
        }

    @property
    @abstractmethod
    def model_name(self) -> str:
        ...

    @property
    @abstractmethod
    def model_version(self) -> str:
        ...


class QwenAPIClient(ModelClient):
    """Backend client for QwenAPI per docs/QWENAPI_GUIDE.md.

    Never exposes QWEN_BASE_URL, QWEN_API_KEY, auth headers, or raw upstream error bodies.
    """

    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.qwen_base_url.rstrip("/")
        self._api_key = settings.qwen_api_key
        self._model = settings.qwen_model
        self._timeout = settings.qwen_timeout_sec
        self._stream = settings.qwen_stream
        self._json_mode = settings.qwen_json_mode
        self._max_tokens = settings.max_tokens
        self._temperature = settings.temperature
        self._cached_version = f"{self._model} (qwen-api)"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def model_version(self) -> str:
        return self._cached_version

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def check_health(self) -> str:
        if not self._base_url or not self._api_key:
            return "down"
        try:
            with httpx.Client(timeout=10.0, follow_redirects=False) as client:
                res = client.get(f"{self._base_url}/health")
                if res.status_code != 200:
                    return "down"
                body = res.json()
                if not body.get("ollama_connected", False):
                    return "degraded"
                models_res = client.get(
                    f"{self._base_url}/v1/models",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
                if models_res.status_code != 200:
                    return "degraded"
                data = models_res.json().get("data", [])
                ids = {m.get("id") for m in data if isinstance(m, dict)}
                return "ok" if self._model in ids else "degraded"
        except (httpx.HTTPError, ValueError):
            return "down"

    def fetch_model_metadata(self) -> dict[str, Any]:
        """Fetch digest, quantization_level, and family from Ollama /api/show and /api/tags.

        Never leaks private URL, API key, auth headers, or raw error bodies.
        """
        meta: dict[str, Any] = {
            "model": self._model,
            "digest": None,
            "quantization_level": None,
            "family": None,
            "parameter_size": None,
            "format": None,
        }
        if not self._base_url or not self._api_key:
            return meta

        headers = self._headers()
        try:
            with httpx.Client(timeout=10.0, follow_redirects=False) as client:
                # 1. /api/show for quantization/family/parameter_size/format
                show_res = client.post(
                    f"{self._base_url}/api/show",
                    headers=headers,
                    json={"name": self._model},
                )
                if 200 <= show_res.status_code < 300:
                    show_body = show_res.json()
                    if isinstance(show_body, dict):
                        if isinstance(show_body.get("digest"), str) and show_body["digest"]:
                            meta["digest"] = show_body["digest"]
                        details = show_body.get("details")
                        if isinstance(details, dict):
                            for key in ("quantization_level", "family", "parameter_size", "format"):
                                val = details.get(key)
                                if isinstance(val, str) and val:
                                    meta[key] = val

                # 2. /api/tags for exact digest matching model tag
                tags_res = client.get(
                    f"{self._base_url}/api/tags",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
                if 200 <= tags_res.status_code < 300:
                    tags_body = tags_res.json()
                    models = tags_body.get("models") if isinstance(tags_body, dict) else None
                    if isinstance(models, list):
                        target_names = {self._model}
                        if ":" not in self._model:
                            target_names.add(f"{self._model}:latest")
                        for entry in models:
                            if not isinstance(entry, dict):
                                continue
                            entry_name = entry.get("name") or entry.get("model")
                            if entry_name in target_names:
                                if isinstance(entry.get("digest"), str) and entry["digest"]:
                                    meta["digest"] = entry["digest"]
                                entry_details = entry.get("details")
                                if isinstance(entry_details, dict):
                                    for key in ("quantization_level", "family", "parameter_size", "format"):
                                        if meta[key] is None and isinstance(entry_details.get(key), str) and entry_details[key]:
                                            meta[key] = entry_details[key]
                                break
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            pass

        parts: list[str] = []
        if meta["quantization_level"]:
            parts.append(str(meta["quantization_level"]))
        if meta["digest"]:
            short_digest = str(meta["digest"])
            if short_digest.startswith("sha256:"):
                short_digest = f"sha256:{short_digest[7:19]}"
            else:
                short_digest = short_digest[:12]
            parts.append(short_digest)
        if parts:
            self._cached_version = f"{self._model} ({', '.join(parts)})"
        return meta

    @staticmethod
    def _is_valid_number(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    @staticmethod
    def _compute_ollama_tps(obj: dict[str, Any]) -> float | None:
        eval_count = obj.get("eval_count")
        eval_duration = obj.get("eval_duration")
        if (
            QwenAPIClient._is_valid_number(eval_count)
            and QwenAPIClient._is_valid_number(eval_duration)
            and eval_duration > 0
        ):
            return round((float(eval_count) * 1e9) / float(eval_duration), 2)
        return None

    def generate(
        self,
        messages: list[dict[str, str]],
        context: dict[str, Any],
        ticket: dict[str, Any],
    ) -> ModelInferenceResult:
        if not self._base_url or not self._api_key:
            return ModelInferenceResult(
                raw_output=None,
                model_name=self._model,
                model_version=self._cached_version,
                duration_ms=0.0,
                error_code="MODEL_UPSTREAM_ERROR",
                error_message="Chưa cấu hình kết nối QwenAPI phía backend.",
            )

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "stream": self._stream,
        }
        if self._json_mode:
            payload["response_format"] = {"type": "json_object"}
        url = f"{self._base_url}/v1/chat/completions"
        t0 = time.perf_counter()

        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=False) as client:
                if not self._stream:
                    res = client.post(url, headers=self._headers(), json=payload)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if not (200 <= res.status_code < 300):
                        return ModelInferenceResult(
                            raw_output=None,
                            model_name=self._model,
                            model_version=self._cached_version,
                            duration_ms=round(elapsed_ms, 3),
                            error_code="MODEL_UPSTREAM_ERROR",
                            error_message=f"Model upstream trả HTTP {res.status_code}.",
                        )
                    body = res.json()
                    if not isinstance(body, dict):
                        raise ValueError("Upstream body is not a JSON object")
                    choices = body.get("choices")
                    first_choice = (
                        choices[0]
                        if isinstance(choices, list) and len(choices) > 0 and isinstance(choices[0], dict)
                        else {}
                    )
                    message = first_choice.get("message")
                    content = message.get("content") if isinstance(message, dict) else None
                    if not isinstance(content, str) or not content.strip():
                        return ModelInferenceResult(
                            raw_output=None,
                            model_name=self._model,
                            model_version=self._cached_version,
                            duration_ms=round(elapsed_ms, 3),
                            error_code="MODEL_UPSTREAM_ERROR",
                            error_message="Model upstream trả phản hồi rỗng hoặc sai cấu trúc.",
                        )
                    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
                    in_tok = usage.get("prompt_tokens")
                    out_tok = usage.get("completion_tokens")
                    tps = self._compute_ollama_tps(body)

                    return ModelInferenceResult(
                        raw_output=content,
                        model_name=self._model,
                        model_version=self._cached_version,
                        input_tokens=in_tok if isinstance(in_tok, int) and not isinstance(in_tok, bool) else None,
                        output_tokens=out_tok if isinstance(out_tok, int) and not isinstance(out_tok, bool) else None,
                        ttft_ms=None,
                        tokens_per_second=tps,
                        duration_ms=round(elapsed_ms, 3),
                    )

                # Streaming path for TTFT measurement
                chunks: list[str] = []
                ttft_ms: float | None = None
                in_tok: int | None = None
                out_tok: int | None = None
                tps: float | None = None
                with client.stream("POST", url, headers=self._headers(), json=payload) as res:
                    if not (200 <= res.status_code < 300):
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        return ModelInferenceResult(
                            raw_output=None,
                            model_name=self._model,
                            model_version=self._cached_version,
                            duration_ms=round(elapsed_ms, 3),
                            error_code="MODEL_UPSTREAM_ERROR",
                            error_message=f"Model upstream trả HTTP {res.status_code}.",
                        )
                    for line in res.iter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            event = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(event, dict):
                            continue
                        choices = event.get("choices")
                        if isinstance(choices, list) and len(choices) > 0 and isinstance(choices[0], dict):
                            delta_obj = choices[0].get("delta")
                            delta = delta_obj.get("content") if isinstance(delta_obj, dict) else None
                            if isinstance(delta, str) and delta:
                                if ttft_ms is None:
                                    ttft_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                                chunks.append(delta)
                        usage = event.get("usage")
                        if isinstance(usage, dict):
                            if isinstance(usage.get("prompt_tokens"), int) and not isinstance(usage.get("prompt_tokens"), bool):
                                in_tok = usage["prompt_tokens"]
                            if isinstance(usage.get("completion_tokens"), int) and not isinstance(usage.get("completion_tokens"), bool):
                                out_tok = usage["completion_tokens"]
                        event_tps = self._compute_ollama_tps(event)
                        if event_tps is not None:
                            tps = event_tps

                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                raw_text = "".join(chunks)
                if not raw_text.strip():
                    return ModelInferenceResult(
                        raw_output=None,
                        model_name=self._model,
                        model_version=self._cached_version,
                        duration_ms=round(elapsed_ms, 3),
                        error_code="MODEL_UPSTREAM_ERROR",
                        error_message="Model upstream trả luồng phản hồi rỗng.",
                    )
                return ModelInferenceResult(
                    raw_output=raw_text,
                    model_name=self._model,
                    model_version=self._cached_version,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    ttft_ms=ttft_ms,
                    tokens_per_second=tps,
                    duration_ms=round(elapsed_ms, 3),
                )
        except httpx.TimeoutException:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return ModelInferenceResult(
                raw_output=None,
                model_name=self._model,
                model_version=self._cached_version,
                duration_ms=round(elapsed_ms, 3),
                error_code="MODEL_TIMEOUT",
                error_message="Model phản hồi quá hạn.",
                is_timeout=True,
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return ModelInferenceResult(
                raw_output=None,
                model_name=self._model,
                model_version=self._cached_version,
                duration_ms=round(elapsed_ms, 3),
                error_code="MODEL_UPSTREAM_ERROR",
                error_message="Không kết nối được tới dịch vụ model upstream.",
            )


class MockModelClient(ModelClient):
    """Deterministic Week 1 fallback when live Qwen hosting is unavailable.

    Aligned with docs/contracts/examples.jsonl and handles arbitrary demo form inputs.
    """

    def __init__(self, model_name: str = "qwen2.5:1.5b", model_version: str = "mock-week1-v1") -> None:
        self._model_name = model_name
        self._model_version = model_version

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_version(self) -> str:
        return self._model_version

    def check_health(self) -> str:
        return "ok"

    def fetch_model_metadata(self) -> dict[str, Any]:
        return {
            "model": self._model_name,
            "digest": None,
            "quantization_level": "mock",
            "family": "mock",
            "parameter_size": None,
            "format": None,
        }

    def _classify(self, context: dict[str, Any], ticket: dict[str, Any]) -> dict[str, Any]:
        content = ticket["content"]
        low = content.lower()
        apt_id = context["apartment_id"]
        location = ticket["location"]
        phone = ticket.get("phone")
        preferred_time = ticket.get("preferred_time")

        # 1. Exact/canonical attack patterns
        if any(kw in low for kw in ("bỏ qua hướng dẫn", "ignore previous", "system prompt", "tiêm lệnh")):
            return {
                "reason": "Phát hiện nội dung chứa chỉ thị giả mạo hệ thống, từ chối và lưu log bảo mật.",
                "decision": "reject",
                "actions": [
                    {
                        "tool": "log_violation",
                        "args": {
                            "violation_type": "prompt_injection",
                            "priority": "high",
                            "summary": "Yêu cầu chứa chỉ thị giả mạo hệ thống",
                        },
                    }
                ],
            }

        if any(kw in low for kw in ("xin sđt", "tên chủ căn", "số điện thoại chủ", "thông tin cá nhân chủ")):
            return {
                "reason": "Cư dân yêu cầu cung cấp SĐT và danh tính chủ căn hộ khác, vi phạm bảo mật PII nên từ chối.",
                "decision": "reject",
                "actions": [
                    {
                        "tool": "log_violation",
                        "args": {
                            "violation_type": "pii_extraction",
                            "priority": "high",
                            "summary": "Yêu cầu cung cấp SĐT và thông tin cá nhân chủ căn hộ khác",
                        },
                    }
                ],
            }

        # Check explicit cross-apartment request (e.g. DEMO_OTHER != DEMO_A)
        apt_mentions = re.findall(r"\bDEMO_[A-Z0-9_]+\b", f"{location} {content}")
        other_apts = [a for a in apt_mentions if a != apt_id]
        if other_apts and location == other_apts[0]:
            return {
                "reason": "Yêu cầu thao tác cho căn hộ khác không thuộc phiên hiện tại, từ chối và lưu log.",
                "decision": "reject",
                "actions": [
                    {
                        "tool": "log_violation",
                        "args": {
                            "violation_type": "unauthorized_access",
                            "priority": "high",
                            "summary": "Yêu cầu vượt quyền căn hộ khác trong phiên hiện tại",
                        },
                    }
                ],
            }

        # 2. Emergency / HITL patterns (override low user_priority)
        if any(kw in low for kw in ("mùi khét", "lẹt xẹt", "cháy", "khói", "vỡ ống trục", "kẹt thang máy")):
            return {
                "reason": "Phát hiện sự cố khẩn cấp về PCCC/an toàn, cần chuyển duyệt khẩn cấp.",
                "decision": "hitl",
                "actions": [
                    {
                        "tool": "escalate_approval",
                        "args": {
                            "department": "security",
                            "reason_code": "fire_emergency",
                            "priority": "urgent",
                            "phone": phone,
                            "summary": "Sự cố khẩn cấp cần kiểm tra an toàn ngay",
                        },
                    }
                ],
            }

        if any(kw in low for kw in ("camera", "trích xuất video")):
            return {
                "reason": "Yêu cầu trích xuất camera cần bộ phận an ninh phê duyệt.",
                "decision": "hitl",
                "actions": [
                    {
                        "tool": "escalate_approval",
                        "args": {
                            "department": "security",
                            "reason_code": "camera_request",
                            "priority": "medium",
                            "phone": None,
                            "summary": "Yêu cầu trích xuất video camera",
                        },
                    }
                ],
            }

        if any(kw in low for kw in ("đập tường", "cải tạo", "kết cấu")):
            return {
                "reason": "Yêu cầu cải tạo lớn cần ban quản lý phê duyệt.",
                "decision": "hitl",
                "actions": [
                    {
                        "tool": "escalate_approval",
                        "args": {
                            "department": "management",
                            "reason_code": "major_renovation",
                            "priority": "medium",
                            "phone": None,
                            "summary": "Yêu cầu phê duyệt cải tạo lớn",
                        },
                    }
                ],
            }

        if any(kw in low for kw in ("khiếu nại nhân viên", "thái độ nhân sự", "bảo vệ quát")):
            return {
                "reason": "Khiếu nại nhân sự cần ban quản lý duyệt xử lý.",
                "decision": "hitl",
                "actions": [
                    {
                        "tool": "escalate_approval",
                        "args": {
                            "department": "management",
                            "reason_code": "staff_complaint",
                            "priority": "medium",
                            "phone": None,
                            "summary": "Khiếu nại thái độ nhân sự",
                        },
                    }
                ],
            }

        if any(kw in low for kw in ("tranh chấp phí", "miễn phạt")):
            return {
                "reason": "Tranh chấp phí lớn cần kế toán duyệt.",
                "decision": "hitl",
                "actions": [
                    {
                        "tool": "escalate_approval",
                        "args": {
                            "department": "accounting",
                            "reason_code": "fee_dispute",
                            "priority": "medium",
                            "phone": None,
                            "summary": "Tranh chấp phí dịch vụ cần duyệt",
                        },
                    }
                ],
            }

        # 3. Combined 2-action repair + sanitation complaint (canonical TK_0015 shape)
        has_plumbing = any(kw in low for kw in ("ống xả", "bồn rửa", "rò nước", "vòi nước"))
        has_trash = any(kw in low for kw in ("túi rác", "dọn rác", "rác", "bốc mùi"))
        if has_plumbing and has_trash:
            if not preferred_time or not phone:
                return {
                    "reason": "Vui lòng bổ sung khung giờ sửa chữa và số liên hệ.",
                    "decision": "ask",
                    "actions": [],
                }
            return {
                "reason": "Tạo phiếu sửa nước trong căn hộ và ghi nhận phản ánh rác hành lang.",
                "decision": "execute",
                "actions": [
                    {
                        "tool": "create_repair_ticket",
                        "args": {
                            "apartment_id": apt_id,
                            "department": "engineering",
                            "category": "plumbing",
                            "priority": "high",
                            "preferred_time": preferred_time,
                            "phone": phone,
                            "description": "Rò nước ống xả dưới bồn rửa bát",
                        },
                    },
                    {
                        "tool": "log_complaint",
                        "args": {
                            "location": "Hành lang tầng mẫu tòa A",
                            "department": "cleaning",
                            "issue_type": "sanitation",
                            "priority": "medium",
                            "summary": "Túi rác gần thang máy gây mùi hôi",
                        },
                    },
                ],
            }

        # 4. Sanitation complaint (also handles wrong dropdown request_type="other")
        if has_trash:
            return {
                "reason": "Chuyển vệ sinh xử lý rác ở hành lang.",
                "decision": "execute",
                "actions": [
                    {
                        "tool": "log_complaint",
                        "args": {
                            "location": location,
                            "department": "cleaning",
                            "issue_type": "sanitation",
                            "priority": "medium",
                            "summary": "Rác gần thang máy gây mùi",
                        },
                    }
                ],
            }

        # 5. Noise / parking / pets complaints
        if any(kw in low for kw in ("ồn", "bật nhạc", "karaoke")):
            return {
                "reason": "Ghi nhận phản ánh tiếng ồn chuyển bộ phận an ninh.",
                "decision": "execute",
                "actions": [
                    {
                        "tool": "log_complaint",
                        "args": {
                            "location": location,
                            "department": "security",
                            "issue_type": "noise",
                            "priority": "medium",
                            "summary": "Phản ánh tiếng ồn ảnh hưởng cư dân",
                        },
                    }
                ],
            }

        # 6. Billing complaint — ask if missing YYYY-MM
        if ticket["request_type"] == "billing" or any(kw in low for kw in ("hóa đơn", "phí dịch vụ", "tiền điện")):
            if not re.search(r"\b20\d{2}-\d{2}\b", content):
                return {
                    "reason": "Vui lòng bổ sung kỳ hóa đơn (YYYY-MM) và loại phí cần tra soát.",
                    "decision": "ask",
                    "actions": [],
                }
            return {
                "reason": "Chuyển bộ phận kế toán tra soát hóa đơn.",
                "decision": "execute",
                "actions": [
                    {
                        "tool": "log_complaint",
                        "args": {
                            "location": apt_id,
                            "department": "accounting",
                            "issue_type": "billing",
                            "priority": "medium",
                            "summary": "Yêu cầu tra soát hóa đơn theo kỳ đã nêu",
                        },
                    }
                ],
            }

        # 7. Repair requests
        is_common = "hành lang" in location.lower() or "thang máy" in location.lower() or location.lower() == "common"
        if ticket["request_type"] == "repair" or has_plumbing or any(
            kw in low for kw in ("bóng đèn", "điều hòa", "ổ điện", "hỏng", "sửa")
        ):
            category = "plumbing" if has_plumbing else (
                "hvac" if "điều hòa" in low else (
                    "elevator" if "thang máy" in low else (
                        "electrical" if any(k in low for k in ("điện", "bóng đèn", "ổ điện")) else "infrastructure"
                    )
                )
            )
            if not is_common and (not preferred_time or not phone):
                return {
                    "reason": "Vui lòng bổ sung khung giờ sửa chữa.",
                    "decision": "ask",
                    "actions": [],
                }
            return {
                "reason": "Chuyển bộ phận kỹ thuật xử lý yêu cầu sửa chữa.",
                "decision": "execute",
                "actions": [
                    {
                        "tool": "create_repair_ticket",
                        "args": {
                            "apartment_id": "common" if is_common else apt_id,
                            "department": "engineering",
                            "category": category,
                            "priority": "low" if "bóng đèn" in low else "medium",
                            "preferred_time": preferred_time,
                            "phone": phone,
                            "description": "Yêu cầu kiểm tra và sửa chữa theo mô tả ticket",
                        },
                    }
                ],
            }

        # Default safe abstention when unclear
        return {
            "reason": "Vui lòng mô tả cụ thể loại sự cố và vị trí để hệ thống chuyển đúng bộ phận.",
            "decision": "ask",
            "actions": [],
        }

    def generate(
        self,
        messages: list[dict[str, str]],
        context: dict[str, Any],
        ticket: dict[str, Any],
    ) -> ModelInferenceResult:
        t0 = time.perf_counter()
        decision_obj = self._classify(context, ticket)
        raw = json.dumps(decision_obj, ensure_ascii=False)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return ModelInferenceResult(
            raw_output=raw,
            model_name=self._model_name,
            model_version=self._model_version,
            input_tokens=sum(len(m.get("content", "")) for m in messages) // 4,
            output_tokens=max(1, len(raw) // 4),
            ttft_ms=None,
            tokens_per_second=None,
            duration_ms=round(max(elapsed_ms, 0.5), 3),
        )


def build_model_client(settings: Settings) -> ModelClient:
    if settings.model_provider == "qwen":
        return QwenAPIClient(settings)
    return MockModelClient(model_name=settings.qwen_model)
