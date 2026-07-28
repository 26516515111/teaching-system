"""Validated, serializable workflow inputs and outputs."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, field_validator

_HTTP_URL = TypeAdapter(HttpUrl)


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CourseChunk(StrictSchema):
    text: str = Field(min_length=1, max_length=50_000)
    source: str | None = Field(default=None, max_length=500)


class UserSnapshot(StrictSchema):
    grade: str | None = None
    learning_level: str | None = None


class KnowledgePoint(StrictSchema):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)


class Gap(StrictSchema):
    knowledge_point: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=298)
    requires_current_info: bool = False


class Outline(StrictSchema):
    title: str = Field(min_length=1)
    learning_objectives: list[str] = Field(min_length=1, max_length=20)
    knowledge_points: list[KnowledgePoint] = Field(min_length=1, max_length=50)


class UnderstandingOutput(StrictSchema):
    outline: Outline
    gaps: list[Gap] = Field(default_factory=list, max_length=50)


class SearchQuestion(StrictSchema):
    query: str = Field(min_length=1, max_length=500)
    knowledge_point: str = Field(min_length=1, max_length=200)


class WebSource(StrictSchema):
    title: str = Field(min_length=1, max_length=500)
    snippet: str = Field(min_length=1, max_length=20_000)
    url: str = Field(min_length=1, max_length=2083)
    accessed_at: datetime
    knowledge_point: str = Field(min_length=1, max_length=200)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return str(_HTTP_URL.validate_python(value))

    @field_validator("accessed_at")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("accessed_at_must_be_utc")
        return value.astimezone(UTC)


class ResearchStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_REQUIRED = "not_required"
