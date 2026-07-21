"""Validated task API request and response contracts."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue

from teaching_learning.approvals.models import ContentType
from teaching_learning.artifacts.models import ArtifactFormat
from teaching_learning.workflows.content_models import RoleContent


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    task_type: Literal["student_review", "teacher_prep"]
    input: dict[str, JsonValue]


class ExerciseResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    exercise_type: Literal["objective", "subjective"]
    prompt: str
    options: list[str] | None
    knowledge_point: str
    max_score: Decimal


class WeaknessResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    knowledge_point: str
    remediation: str


class ScoreResult(BaseModel):
    total_score: Decimal
    total_possible: Decimal
    error_rate: Decimal
    weaknesses: list[WeaknessResult]


class ContentVersionResult(BaseModel):
    id: UUID
    task_id: UUID
    version_number: int
    content_type: ContentType
    content: RoleContent
    parent_version_id: UUID | None
    created_at: datetime


class ArtifactResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    format: ArtifactFormat
    size_bytes: int


class TaskResult(BaseModel):
    exercises: list[ExerciseResult]
    version: ContentVersionResult | None
    score: ScoreResult | None
    artifacts: list[ArtifactResult]


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID | None
    owner_id: UUID
    owner_role: Literal["student", "teacher"]
    task_type: str | None
    thread_id: str | None
    status: str
    input_snapshot: dict[str, object] | None
    error: str | None
    version_id: UUID | None
    created_at: datetime
    updated_at: datetime
    result: TaskResult | None = None
