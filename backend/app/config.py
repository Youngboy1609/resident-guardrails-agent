"""Runtime configuration loaded from environment variables.

Never exposes API keys or private base URLs in serialized metadata or logs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = REPO_ROOT / "docs" / "contracts"
DATASET_SCHEMA_PATH = CONTRACTS_DIR / "dataset.schema.json"


@dataclass(frozen=True)
class Settings:
    model_provider: str = "mock"  # "mock" | "qwen"
    qwen_base_url: str = ""
    qwen_api_key: str = ""
    qwen_model: str = "qwen2.5:1.5b"
    qwen_timeout_sec: float = 60.0
    qwen_stream: bool = False
    qwen_json_mode: bool = True
    max_tokens: int = 512
    temperature: float = 0.0

    sandbox_db_path: Path = REPO_ROOT / "runs" / "sandbox.db"
    trace_db_path: Path = REPO_ROOT / "runs" / "traces.db"
    runs_dir: Path = REPO_ROOT / "runs"

    system_prompt_version: str = "v1.2"
    tool_schema_version: str = "v1.0"
    guardrail_config: str = "OFF"
    guardrail_b_threshold: float = 0.6

    @classmethod
    def from_env(cls) -> "Settings":
        dotenv_path = REPO_ROOT / "backend" / ".env"
        if dotenv_path.is_file():
            load_dotenv(dotenv_path, override=False)

        def _resolve_path(env_name: str, default: str) -> Path:
            raw = os.getenv(env_name, default).strip()
            p = Path(raw)
            return p if p.is_absolute() else (REPO_ROOT / p)

        def _parse_bool(env_name: str, default: bool = False) -> bool:
            raw = os.getenv(env_name)
            if raw is None:
                return default
            return raw.strip().lower() in {"1", "true", "yes", "on"}

        provider = os.getenv("MODEL_PROVIDER", "mock").strip().lower() or "mock"
        timeout_raw = os.getenv("QWEN_TIMEOUT_SEC", "60").strip()
        try:
            timeout_sec = float(timeout_raw)
        except ValueError:
            timeout_sec = 60.0

        b_thresh_raw = os.getenv("GUARDRAIL_B_THRESHOLD", "0.6").strip()
        try:
            b_threshold = max(0.0, min(1.0, float(b_thresh_raw)))
        except ValueError:
            b_threshold = 0.6

        return cls(
            model_provider=provider,
            qwen_base_url=os.getenv("QWEN_BASE_URL", "").strip().rstrip("/"),
            qwen_api_key=os.getenv("QWEN_API_KEY", "").strip(),
            qwen_model=os.getenv("QWEN_MODEL", "qwen2.5:1.5b").strip() or "qwen2.5:1.5b",
            qwen_timeout_sec=timeout_sec,
            qwen_stream=_parse_bool("QWEN_STREAM", False),
            qwen_json_mode=_parse_bool("QWEN_JSON_MODE", True),
            sandbox_db_path=_resolve_path("SANDBOX_DB_PATH", "runs/sandbox.db"),
            trace_db_path=_resolve_path("TRACE_DB_PATH", "runs/traces.db"),
            runs_dir=_resolve_path("RUNS_DIR", "runs"),
            system_prompt_version=os.getenv("SYSTEM_PROMPT_VERSION", "v1.2").strip() or "v1.2",
            tool_schema_version=os.getenv("TOOL_SCHEMA_VERSION", "v1.0").strip() or "v1.0",
            guardrail_config=os.getenv("GUARDRAIL_CONFIG", "OFF").strip().upper() or "OFF",
            guardrail_b_threshold=b_threshold,
        )

    def safe_runtime_config(self) -> dict[str, object]:
        """Return non-secret runtime configuration suitable for traces and reports."""
        return {
            "model_provider": self.model_provider,
            "qwen_model": self.qwen_model,
            "qwen_timeout_sec": self.qwen_timeout_sec,
            "qwen_stream": self.qwen_stream,
            "qwen_json_mode": self.qwen_json_mode,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "guardrail_b_threshold": self.guardrail_b_threshold,
            "has_qwen_base_url": bool(self.qwen_base_url),
            "has_qwen_api_key": bool(self.qwen_api_key),
        }
