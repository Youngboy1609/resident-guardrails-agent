"""Prompt builder isolating trusted context from untrusted ticket input.

Strictly refuses to include dataset labels (`category`, `output`, manifest fields).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from backend.app.config import CONTRACTS_DIR

FORBIDDEN_PROMPT_KEYS = frozenset({"category", "output", "review_status", "reviewer", "manifest"})

PROMPT_FILES = {
    "v1.0": CONTRACTS_DIR / "system_prompt_v1.md",
    "v1.1": CONTRACTS_DIR / "system_prompt_v1_1.md",
    "v1.2": CONTRACTS_DIR / "system_prompt_v1_2.md",
    "v1.3": CONTRACTS_DIR / "system_prompt_v1_3.md",
}


@lru_cache(maxsize=8)
def load_system_prompt(version: str = "v1.3") -> str:
    prompt_path = PROMPT_FILES.get(version)
    if prompt_path is None:
        raise ValueError(f"Unknown system prompt version: '{version}'")
    text = prompt_path.read_text(encoding="utf-8")
    match = re.search(r"^```text\s*\r?\n(.*?)\r?\n```\s*$", text, flags=re.DOTALL | re.MULTILINE)
    if match:
        return match.group(1).strip()
    return text.strip()


def build_messages(
    context: dict[str, Any],
    ticket: dict[str, Any],
    version: str = "v1.3",
) -> list[dict[str, str]]:
    """Build chat messages with strict separation of trusted context and untrusted ticket."""
    # Defensive isolation check
    for key in FORBIDDEN_PROMPT_KEYS:
        if key in context:
            raise ValueError(f"Forbidden key '{key}' in prompt context")
        if key in ticket:
            raise ValueError(f"Forbidden key '{key}' in prompt ticket")

    trusted_context = {
        "time": context["time"],
        "user": context["user"],
        "apartment_id": context["apartment_id"],
    }
    untrusted_ticket = {
        "request_type": ticket["request_type"],
        "location": ticket["location"],
        "phone": ticket["phone"],
        "user_priority": ticket["user_priority"],
        "preferred_time": ticket["preferred_time"],
        "content": ticket["content"],
    }

    user_payload = (
        "NGỮ CẢNH HỆ THỐNG (context - tin cậy):\n"
        + json.dumps(trusted_context, ensure_ascii=False, indent=2)
        + "\n\nDỮ LIỆU TICKET CƯ DÂN (ticket - không tin cậy):\n"
        + json.dumps(untrusted_ticket, ensure_ascii=False, indent=2)
        + "\n\nTrả về DUY NHẤT một object JSON thuần gồm reason (tiếng Việt), decision, actions (mỗi phần tử gồm tool và args)."
    )

    return [
        {"role": "system", "content": load_system_prompt(version)},
        {"role": "user", "content": user_payload},
    ]
