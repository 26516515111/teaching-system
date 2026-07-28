"""Public result envelope returned by capability subgraphs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class CapabilityResult(BaseModel):
    """Small, serializable boundary between parent graphs and capabilities."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["completed", "waiting", "failed", "needs_attention"]
    output: dict[str, JsonValue] = Field(default_factory=dict)
    error_code: str | None = None
    retryable: bool = False
    attention_required: bool = False
    fingerprint: str | None = None
