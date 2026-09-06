from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class KnowledgePointLearningProfile(BaseModel):
    knowledge_point: str
    attempt_count: int = Field(ge=0)
    correct_count: int = Field(ge=0)
    mastery_rate: float | None = Field(default=None, ge=0, le=1)
    error_rate: float | None = Field(default=None, ge=0, le=1)
    recent_error_count: int = Field(ge=0)
    last_review_at: datetime | None = None
    recent_error_patterns: list[str] = Field(default_factory=list)
    priority: Literal["high", "medium", "low", "insufficient_data"]


class StudentLearningProfile(BaseModel):
    student_id: UUID
    course_id: UUID
    knowledge_points: list[KnowledgePointLearningProfile]
    snapshot_at: datetime
    snapshot_version: str


class StudentLearningProfileQuery(BaseModel):
    knowledge_points: list[str] = Field(default_factory=list, max_length=50)
