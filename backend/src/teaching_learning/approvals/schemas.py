"""Strict approval requests and bounded API responses."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from teaching_learning.approvals.models import ApprovalDecision, ContentType


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID
    decision: ApprovalDecision
    feedback: str | None = Field(default=None, max_length=4000)

    @field_validator("feedback")
    @classmethod
    def trim_feedback(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def feedback_required_for_rejection(self) -> "ApprovalRequest":
        if self.decision is ApprovalDecision.REJECTED and not self.feedback:
            raise ValueError("rejection_feedback_required")
        return self


class ContentVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    version_number: int
    content_type: ContentType
    content: dict[str, object]
    parent_version_id: UUID | None
    created_at: datetime


class ApprovalResponse(BaseModel):
    id: UUID
    task_id: UUID
    content_version_id: UUID
    reviewer_id: UUID
    decision: ApprovalDecision
    feedback: str | None
    decided_at: datetime
    audit_event_id: UUID
    outbox_event_id: UUID


class ApprovalViewResponse(BaseModel):
    version: ContentVersionResponse
    approval: ApprovalResponse | None
