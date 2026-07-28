"""Validated document API response schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from teaching_learning.knowledge.models import DocumentState


class DocumentResponse(BaseModel):
    """Public document metadata, intentionally excluding its storage key."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    uploader_id: UUID
    original_filename: str
    mime_type: str
    content_hash: str
    state: DocumentState
    error_summary: str | None
    created_at: datetime
    updated_at: datetime
