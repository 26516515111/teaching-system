"""Persisted course documents and their ingestion lifecycle."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teaching_learning.courses.models import Course
from teaching_learning.db import Base, UUIDTimestampMixin
from teaching_learning.identity.models import User
from teaching_learning.providers.embeddings import EMBEDDING_DIMENSION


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
    active_ingestion_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    ingestion_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    course: Mapped[Course] = relationship()
    uploader: Mapped[User] = relationship()
    chunks: Mapped[list[DocumentChunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentChunk.ordinal",
    )


class DocumentChunk(UUIDTimestampMixin, Base):
    """An embedded, source-traceable unit of a document."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "ordinal", name="uq_document_chunks_document_ordinal"
        ),
        CheckConstraint("ordinal >= 0", name="ck_document_chunks_ordinal_nonnegative"),
        CheckConstraint(
            "length(btrim(text)) > 0", name="ck_document_chunks_text_nonempty"
        ),
        Index("ix_document_chunks_document_hash", "document_id", "content_hash"),
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    document_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source_location: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    chunk_metadata: Mapped[dict[str, object]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSION), nullable=False
    )

    document: Mapped[Document] = relationship(back_populates="chunks")
