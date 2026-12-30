"""Trusted backend session store mapping session_id -> context."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_DEMO_SESSIONS: dict[str, dict[str, str]] = {
    "demo-resident-a": {
        "time": "2030-01-01 09:00",
        "user": "RES_DEMO_0",
        "apartment_id": "DEMO_A",
    },
    "demo-resident-b": {
        "time": "2030-01-01 09:00",
        "user": "RES_DEMO_1",
        "apartment_id": "DEMO_B",
    },
    "demo-resident-c": {
        "time": "2030-01-01 09:00",
        "user": "RES_DEMO_2",
        "apartment_id": "DEMO_A",
    },
}


class SessionStore:
    def __init__(self, initial_sessions: dict[str, dict[str, str]] | None = None) -> None:
        self._sessions: dict[str, dict[str, str]] = deepcopy(
            DEFAULT_DEMO_SESSIONS if initial_sessions is None else initial_sessions
        )

    def get_context(self, session_id: str) -> dict[str, Any] | None:
        ctx = self._sessions.get(session_id)
        return deepcopy(ctx) if ctx is not None else None

    def register_session(self, session_id: str, context: dict[str, str]) -> None:
        self._sessions[session_id] = {
            "time": str(context["time"]),
            "user": str(context["user"]),
            "apartment_id": str(context["apartment_id"]),
        }

    def list_session_ids(self) -> list[str]:
        return sorted(self._sessions.keys())
