"""Scored-attempt result contract consumed by student workflows."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ScoredAttemptResult(BaseModel):
    """Small JSON-safe interface published after durable assessment scoring."""

    model_config = ConfigDict(extra="forbid")

    attempt_id: UUID
    scoring_version: Literal[1]
    error_rate: Decimal = Field(ge=0, le=1)
    wrong_question_ids: list[UUID] = Field(default_factory=list)
