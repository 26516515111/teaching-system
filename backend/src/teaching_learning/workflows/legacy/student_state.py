"""Checkpoint-safe state and resume envelopes for student review."""

from typing import Literal, TypedDict

from pydantic import Field, JsonValue

from teaching_learning.workflows.common.contracts.events import (
    ApprovalDecisionEnvelope as ApprovalDecisionEnvelope,
)
from teaching_learning.workflows.common.contracts.events import (
    StrictResumeEnvelope as StrictResumeEnvelope,
)


class StudentReviewState(TypedDict, total=False):
    # task/version 字段标识当前执行对象；status、resume_valid 和
    # processed_event_ids 共同保证 interrupt 恢复不会重复消费事件。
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
    manual_review_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool


class AttemptScoredEnvelope(StrictResumeEnvelope):
    kind: Literal["attempt_scored"]
    error_rate: float = Field(ge=0, le=1)
    evidence: dict[str, JsonValue]
