"""Versioned interrupt-resume event contract."""

from __future__ import annotations

from collections.abc import Collection
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)


class StrictResumeEnvelope(BaseModel):
    """Legacy-compatible identity fields shared by interrupt resume events."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    task_id: UUID
    version_id: UUID


class ApprovalDecisionEnvelope(StrictResumeEnvelope):
    """Validated approval decision consumed by teacher and student graphs."""

    kind: Literal["approval_decision"]
    decision: Literal["approved", "rejected"]
    feedback: str | None = Field(default=None, min_length=1, max_length=4000)

    @field_validator("feedback")
    @classmethod
    def trim_feedback(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def require_rejection_feedback(self) -> "ApprovalDecisionEnvelope":
        if self.decision == "rejected" and not self.feedback:
            raise ValueError("rejection_feedback_required")
        return self


class ResumeEvent(BaseModel):
    """Fields every workflow resume event must carry for idempotent recovery."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    thread_id: str
    task_id: UUID
    version_id: UUID
    event_type: str
    actor_id: UUID
    payload: dict[str, JsonValue] = Field(default_factory=dict)

    def matches(
        self,
        *,
        thread_id: str,
        task_id: UUID,
        version_id: UUID,
        actor_id: UUID,
        event_type: str,
        processed_event_ids: Collection[UUID],
    ) -> bool:
        """Return whether this event may resume the current checkpoint wait."""

        return (
            self.thread_id == thread_id
            and self.task_id == task_id
            and self.version_id == version_id
            and self.actor_id == actor_id
            and self.event_type == event_type
            and self.event_id not in processed_event_ids
        )
