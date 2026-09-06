"""Immutable content versions, approvals, audit evidence, and resume outbox."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teaching_learning.db import Base, utc_now

if TYPE_CHECKING:
    from teaching_learning.assessments.models import Task
    from teaching_learning.identity.models import User


class ContentType(StrEnum):
    STUDENT_REVIEW = "student_review"
    TEACHER_MATERIAL = "teacher_material"
    EXERCISE_SET = "exercise_set"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class ContentVersion(Base):
    """One immutable, strictly validated structured-content snapshot."""

    __tablename__ = "content_versions"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "version_number", name="uq_content_versions_task_number"
        ),
        UniqueConstraint("id", "task_id", name="uq_content_versions_id_task"),
        ForeignKeyConstraint(
            ["parent_version_id", "task_id"],
            ["content_versions.id", "content_versions.task_id"],
            name="fk_content_versions_parent_same_task",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "version_number > 0", name="ck_content_versions_number_positive"
        ),
        CheckConstraint(
            "octet_length(content::text) <= 262144",
            name="ck_content_versions_content_size",
        ),
        Index("ix_content_versions_task_created", "task_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[ContentType] = mapped_column(
        Enum(
            ContentType,
            name="content_type",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    content: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    audit_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    parent_version_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    task: Mapped[Task] = relationship(
        back_populates="content_versions", foreign_keys=[task_id]
    )


class Approval(Base):
    """An immutable decision for exactly one task version and reviewer."""

    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "content_version_id",
            "reviewer_id",
            name="uq_approvals_task_version_reviewer",
        ),
        ForeignKeyConstraint(
            ["content_version_id", "task_id"],
            ["content_versions.id", "content_versions.task_id"],
            name="fk_approvals_version_same_task",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "task_id",
            "reviewer_id",
            "idempotency_key",
            name="uq_approvals_task_reviewer_key",
        ),
        CheckConstraint(
            "(decision = 'rejected' AND feedback IS NOT NULL "
            "AND length(btrim(feedback)) > 0) OR decision = 'approved'",
            name="ck_approvals_rejection_feedback",
        ),
        CheckConstraint(
            "feedback IS NULL OR length(feedback) <= 4000",
            name="ck_approvals_feedback_size",
        ),
        Index("ix_approvals_task_decided", "task_id", "decided_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=False
    )
    content_version_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    reviewer_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    decision: Mapped[ApprovalDecision] = mapped_column(
        Enum(
            ApprovalDecision,
            name="approval_decision",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    task: Mapped[Task] = relationship(foreign_keys=[task_id])
    content_version: Mapped[ContentVersion] = relationship(overlaps="task")
    reviewer: Mapped[User] = relationship(foreign_keys=[reviewer_id])
    audit_event: Mapped[AuditEvent] = relationship(back_populates="approval")
    outbox_event: Mapped[ResumeOutboxEvent] = relationship(back_populates="approval")


class AuditEvent(Base):
    """Security-safe evidence for an approval decision."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            "octet_length(metadata::text) <= 4096",
            name="ck_audit_events_metadata_size",
        ),
        Index("ix_audit_events_task_occurred", "task_id", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    approval_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("approvals.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    actor_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=False
    )
    content_version_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("content_versions.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    event_metadata: Mapped[dict[str, object]] = mapped_column(
        "metadata", JSONB, nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    approval: Mapped[Approval] = relationship(back_populates="audit_event")


class ResumeOutboxEvent(Base):
    """Pending contract for a later worker to resume the owning graph thread."""

    __tablename__ = "resume_outbox_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'published')", name="ck_resume_outbox_pending"
        ),
        CheckConstraint(
            "octet_length(payload::text) <= 8192",
            name="ck_resume_outbox_payload_size",
        ),
        Index("ix_resume_outbox_status_created", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    approval_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("approvals.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="RESTRICT"), nullable=False
    )
    content_version_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("content_versions.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    event_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    approval: Mapped[Approval] = relationship(back_populates="outbox_event")
