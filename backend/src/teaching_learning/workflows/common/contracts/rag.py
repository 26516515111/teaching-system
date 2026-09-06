"""Provider-neutral contracts for course-scoped agentic retrieval."""

from __future__ import annotations

from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CourseRagQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2_000)
    purpose: str = Field(default="", max_length=500)
    top_k: int = Field(default=12, ge=1, le=50)
    max_chunk_chars: int = Field(default=6_000, ge=1, le=20_000)
    max_total_chars: int = Field(default=48_000, ge=1, le=100_000)


class TrustedCourseKnowledgeScope(BaseModel):
    """Server-created scope. Tool arguments must never widen this object."""

    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    mode: Literal["all_documents", "selected_documents"] = "all_documents"
    selected_document_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_selection(self) -> "TrustedCourseKnowledgeScope":
        if self.mode == "all_documents" and self.selected_document_ids:
            raise ValueError("unexpected_selected_document_ids")
        if self.mode == "selected_documents" and not self.selected_document_ids:
            raise ValueError("selected_documents_required")
        return self


class KnowledgeEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    document_id: UUID
    source: str
    locator: str
    content: str


class CourseKnowledgeRetriever(Protocol):
    async def retrieve(
        self, query: CourseRagQuery, *, scope: TrustedCourseKnowledgeScope
    ) -> list[KnowledgeEvidence]: ...
