"""ORM facts coordinating Agent Memory side effects."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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
from sqlalchemy.orm import Mapped, mapped_column

from teaching_learning.db import Base, UUIDTimestampMixin, utc_now


class TaskBranch(UUIDTimestampMixin, Base):
    __tablename__ = "task_branches"
    __table_args__ = (
        UniqueConstraint("task_id", "branch_no", name="uq_task_branches_number"),
        UniqueConstraint("task_id", "id", name="uq_task_branches_task_id_id"),
        ForeignKeyConstraint(
            ["task_id", "parent_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_branches_parent_same_task",
            ondelete="RESTRICT",
        ),
        CheckConstraint("branch_no > 0", name="ck_task_branches_number_positive"),
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    branch_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_branch_id: Mapped[UUID | None] = mapped_column(Uuid)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    fork_checkpoint_ns: Mapped[str | None] = mapped_column(String(255))
    fork_checkpoint_id: Mapped[str | None] = mapped_column(String(255))
    runtime_revision: Mapped[str] = mapped_column(String(100), nullable=False)
    created_by_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskFeedback(UUIDTimestampMixin, Base):
    __tablename__ = "task_feedback"
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_feedback_branch_same_task",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "actor_id", "idempotency_key", name="uq_task_feedback_actor_key"
        ),
        UniqueConstraint(
            "task_id",
            "branch_id",
            "actor_id",
            "target_kind",
            "target_ref",
            name="uq_task_feedback_target",
        ),
        UniqueConstraint(
            "task_id",
            "branch_id",
            "actor_id",
            "target_kind",
            "result_fingerprint",
            name="uq_task_feedback_result_fingerprint",
        ),
        CheckConstraint(
            "rating IN ('positive', 'negative')", name="ck_task_feedback_rating"
        ),
    )
    task_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    branch_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    actor_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    target_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    result_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    episode_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    profile_update_status: Mapped[str] = mapped_column(String(32), nullable=False)
    profile_revision: Mapped[int | None] = mapped_column(Integer)


class TaskRollbackRequest(UUIDTimestampMixin, Base):
    __tablename__ = "task_rollback_requests"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "actor_id", "idempotency_key", name="uq_task_rollback_key"
        ),
        CheckConstraint("mode IN ('replay', 'patch')", name="ck_task_rollback_mode"),
        ForeignKeyConstraint(
            ["task_id", "source_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_rollback_source_same_task",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["task_id", "new_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_rollback_new_same_task",
            ondelete="RESTRICT",
        ),
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    source_branch_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    new_branch_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    target_thread_id: Mapped[str] = mapped_column(String(100), nullable=False)
    target_checkpoint_ns: Mapped[str] = mapped_column(
        String(255), nullable=False, default=""
    )
    target_checkpoint_id: Mapped[str] = mapped_column(String(255), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    input_patch: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    runtime_revision: Mapped[str] = mapped_column(String(100), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MemoryWorkOutbox(UUIDTimestampMixin, Base):
    __tablename__ = "memory_work_outbox"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_memory_work_outbox_dedupe"),
        Index("ix_memory_work_outbox_pending", "status", "next_attempt_at"),
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    task_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE")
    )
    branch_id: Mapped[UUID | None] = mapped_column(Uuid)
    feedback_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("task_feedback.id", ondelete="CASCADE")
    )
    rollback_request_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("task_rollback_requests.id", ondelete="CASCADE")
    )
    depends_on_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("memory_work_outbox.id", ondelete="RESTRICT")
    )
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE")
    )
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
