"""Persisted course documents and their ingestion lifecycle."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import Enum, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teaching_learning.courses.models import Course
from teaching_learning.db import Base, UUIDTimestampMixin
from teaching_learning.identity.models import User


class DocumentState(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Document(UUIDTimestampMixin, Base):
    """A safely stored course source awaiting or completing ingestion."""

    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_course_state", "course_id", "state"),
        Index("ix_documents_content_hash", "content_hash"),
        Index("ix_documents_storage_key", "storage_key"),
    )

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    uploader_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(160), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    state: Mapped[DocumentState] = mapped_column(
        Enum(
            DocumentState,
            name="document_state",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=DocumentState.PENDING,
        nullable=False,
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    course: Mapped[Course] = relationship()
    uploader: Mapped[User] = relationship()
