"""Environment-only configuration for the standalone MCP processes."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _read_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name.lower()}_must_be_boolean")


@dataclass(frozen=True)
class Settings:
    search_api_key: str | None
    search_base_url: str
    search_timeout_seconds: float
    fake_search: bool
    output_dir: Path
    pdf_font_path: Path | None

    @classmethod
    def from_env(cls) -> Settings:
        timeout = float(os.environ.get("TL_MCP_SEARCH_TIMEOUT_SECONDS", "15"))
        if timeout <= 0:
            raise ValueError("search_timeout_seconds_must_be_positive")
        font = os.environ.get("TL_MCP_PDF_FONT_PATH")
        return cls(
            search_api_key=os.environ.get("TL_MCP_SEARCH_API_KEY") or None,
            search_base_url=os.environ.get(
                "TL_MCP_SEARCH_BASE_URL", "https://api.tavily.com"
            ).rstrip("/"),
            search_timeout_seconds=timeout,
            fake_search=_read_bool("TL_MCP_FAKE_SEARCH"),
            output_dir=Path(
                os.environ.get("TL_MCP_OUTPUT_DIR", "mcp-output")
            ).resolve(),
            pdf_font_path=Path(font).resolve() if font else None,
        )
