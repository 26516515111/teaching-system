"""Persisted artifact metadata and validated renderer input."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teaching_learning.db import Base, utc_now
from teaching_learning.identity.models import UserRole
from teaching_learning.workflows.content_models import (
    CitationRef,
    TeacherMaterialContent,
    VersionedContent,
)

if TYPE_CHECKING:
    from teaching_learning.approvals.models import ContentVersion


class ArtifactFormat(StrEnum):
    MARKDOWN = "markdown"
    PDF = "pdf"
    DOCX = "docx"
    PPTX = "pptx"


FORMAT_MIME_TYPES: dict[ArtifactFormat, str] = {
    ArtifactFormat.MARKDOWN: "text/markdown; charset=utf-8",
    ArtifactFormat.PDF: "application/pdf",
    ArtifactFormat.DOCX: (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ),
    ArtifactFormat.PPTX: (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    ),
}

FORMAT_EXTENSIONS: dict[ArtifactFormat, str] = {
    ArtifactFormat.MARKDOWN: "md",
    ArtifactFormat.PDF: "pdf",
    ArtifactFormat.DOCX: "docx",
    ArtifactFormat.PPTX: "pptx",
}

ROLE_FORMATS: dict[UserRole, tuple[ArtifactFormat, ...]] = {
    UserRole.STUDENT: (ArtifactFormat.MARKDOWN, ArtifactFormat.PDF),
    UserRole.TEACHER: (ArtifactFormat.DOCX,),
}


class CitationResolutionError(ValueError):
    """Raised before rendering when a citation reference has no definition."""


@dataclass(frozen=True)
class ApprovedContent:
    """Strict renderer boundary populated only by an approval-aware repository."""

    source_version_id: UUID
    version: VersionedContent
    owner_role: UserRole
    citations: tuple[CitationRef, ...]

    @classmethod
    def from_version(
        cls,
        source_version_id: UUID,
        version: VersionedContent,
        *,
        owner_role: UserRole | None = None,
    ) -> ApprovedContent:
        role = owner_role or UserRole(version.content.audience)
        if role.value != version.content.audience:
            raise ValueError("owner_role_content_mismatch")
        citations: tuple[CitationRef, ...] = ()
        if isinstance(version.content, TeacherMaterialContent):
            citations = tuple(version.content.citations)
            known = {citation.id for citation in citations}
            referenced = {
                citation_id
                for section in version.content.lesson.sections
                for citation_id in section.citations
            } | {
                citation_id
                for slide in version.content.slides
                for citation_id in slide.citations
            }
            if not referenced <= known:
                raise CitationResolutionError("unresolved_citation")
        return cls(source_version_id, version, role, citations)


class Artifact(Base):
    """One immutable binary representation of an approved content version."""

    __tablename__ = "artifacts"
    __table_args__ = (
        UniqueConstraint(
            "source_version_id", "format", name="uq_artifacts_source_format"
        ),
        CheckConstraint("size_bytes > 0", name="ck_artifacts_size_positive"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="ck_artifacts_sha256_hex"),
        Index("ix_artifacts_source_created", "source_version_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    source_version_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("content_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    format: Mapped[ArtifactFormat] = mapped_column(
        Enum(
            ArtifactFormat,
            name="artifact_format",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(160), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    source_version: Mapped[ContentVersion] = relationship()
