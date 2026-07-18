"""Validated task API request and response contracts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    task_type: Literal["student_review", "teacher_prep"]
    input: dict[str, JsonValue]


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
