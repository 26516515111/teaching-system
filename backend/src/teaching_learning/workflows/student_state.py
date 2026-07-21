"""Checkpoint-safe state and resume envelopes for student review."""

from typing import Literal, TypedDict
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)


class StudentReviewState(TypedDict, total=False):
    task_id: str
    learning_goal: str
    source_sections: list[dict[str, str]]
    status: str
    version_id: str
    approved_version_id: str | None
    remediation_round: int
    revision_count: int
    high_error_threshold: float
    error_rate: float
    scoring_evidence: dict[str, JsonValue]
    rejection_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool


class StrictResumeEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    task_id: UUID
    version_id: UUID


class AttemptScoredEnvelope(StrictResumeEnvelope):
    kind: Literal["attempt_scored"]
    error_rate: float = Field(ge=0, le=1)
    evidence: dict[str, JsonValue]


class ApprovalDecisionEnvelope(StrictResumeEnvelope):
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
