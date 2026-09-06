"""Durable dispatch, delivery-idempotency, and progress models."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from teaching_learning.db import Base, utc_now


class TaskDispatchOutbox(Base):
    """A transactionally-created request to publish one task delivery."""

    __tablename__ = "task_dispatch_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'publishing', 'published')",
            name="ck_task_dispatch_outbox_status",
        ),
        Index("ix_task_dispatch_outbox_pending", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    delivery_id: Mapped[UUID] = mapped_column(
        Uuid, nullable=False, unique=True, default=uuid4
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ManualReviewResumeOutbox(Base):
    """A durable request to rerun a terminal task with human feedback."""

    __tablename__ = "manual_review_resume_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'published')",
            name="ck_manual_review_resume_outbox_status",
        ),
        UniqueConstraint(
            "task_id",
            "actor_id",
            "idempotency_key",
            name="uq_manual_review_resume_idempotency",
        ),
        Index("ix_manual_review_resume_pending", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    feedback: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class WrongBookSelectionOutbox(Base):
    """学生错题选择的事务恢复事件。"""

    __tablename__ = "wrong_book_selection_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'published')",
            name="ck_wrong_book_selection_outbox_status",
        ),
        UniqueConstraint(
            "task_id",
            "actor_id",
            "idempotency_key",
            name="uq_wrong_book_selection_idempotency",
        ),
        Index("ix_wrong_book_selection_pending", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("content_versions.id", ondelete="RESTRICT"), nullable=False
    )
    selected_wrong_question_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class TaskDelivery(Base):
    """One uniquely identified worker delivery or resume event result."""

    __tablename__ = "task_deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_task_deliveries_status",
        ),
        UniqueConstraint("resume_event_id", name="uq_task_deliveries_resume_event"),
        Index("ix_task_deliveries_task_created", "task_id", "created_at"),
    )

    delivery_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    resume_event_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskProgressEvent(Base):
    """Task-local monotonically increasing durable SSE event."""

    __tablename__ = "task_progress_events"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "event_id", name="uq_task_progress_events_task_event"
        ),
        CheckConstraint("event_id > 0", name="ck_task_progress_event_positive"),
        Index("ix_task_progress_events_task_event", "task_id", "event_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(100), nullable=False)
    data: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
