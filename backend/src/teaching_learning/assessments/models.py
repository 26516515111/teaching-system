"""Persisted exercises, attempts, scored answers, and weaknesses."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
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
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teaching_learning.db import Base, UUIDTimestampMixin, utc_now
from teaching_learning.identity.models import User, UserRole

if TYPE_CHECKING:
    from teaching_learning.approvals.models import ContentVersion


class ExerciseType(StrEnum):
    OBJECTIVE = "objective"
    SUBJECTIVE = "subjective"


class ScoringMethod(StrEnum):
    RULE = "rule"
    RUBRIC = "rubric"


class Task(UUIDTimestampMixin, Base):
    """Role-owned workflow task shared by approvals and student attempts."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'queued', 'running', 'waiting_answer', "
            "'waiting_approval', 'completed', 'failed', 'needs_attention')",
            name="ck_tasks_known_status",
        ),
        ForeignKeyConstraint(
            ["version_id", "id"],
            ["content_versions.id", "content_versions.task_id"],
            name="tasks_version_id_fkey",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["id", "active_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_tasks_active_branch",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        CheckConstraint(
            "(owner_role = 'student' AND student_id = owner_id) OR "
            "(owner_role = 'teacher' AND student_id IS NULL)",
            name="ck_tasks_owner_role_consistent",
        ),
        CheckConstraint(
            "task_type IS NULL OR "
            "(owner_role = 'student' AND task_type IN "
            "('student_review', 'review_material', 'teacher_homework', "
            "'self_exercise')) OR "
            "(owner_role = 'teacher' AND task_type IN "
            "('teacher_prep', 'lesson_plan', 'teacher_exercise'))",
            name="ck_tasks_role_task_type",
        ),
        CheckConstraint(
            "(deleted_at IS NULL) = (deleted_by_id IS NULL)",
            name="ck_tasks_soft_delete_metadata",
        ),
        Index("ix_tasks_student_status", "student_id", "status"),
        Index("ix_tasks_owner_status", "owner_id", "owner_role", "status"),
        Index(
            "ix_tasks_owner_active_created",
            "owner_id",
            "owner_role",
            "deleted_at",
            "created_at",
        ),
        Index("ix_tasks_deleted_course", "course_id", "deleted_at"),
    )

    student_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("courses.id", ondelete="RESTRICT"), nullable=True
    )
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    owner_role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            values_callable=lambda enum_type: [member.value for member in enum_type],
            create_constraint=False,
        ),
        nullable=False,
    )
    version_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    active_branch_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    task_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    thread_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, unique=True
    )
    input_snapshot: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, nullable=True
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )

    student: Mapped[User | None] = relationship(foreign_keys=[student_id])
    owner: Mapped[User] = relationship(foreign_keys=[owner_id])
    current_version: Mapped[ContentVersion | None] = relationship(
        foreign_keys=[version_id], post_update=True
    )
    content_versions: Mapped[list[ContentVersion]] = relationship(
        back_populates="task", foreign_keys="ContentVersion.task_id"
    )
    exercises: Mapped[list[Exercise]] = relationship(
        back_populates="task", cascade="all, delete-orphan", passive_deletes=True
    )
    attempts: Mapped[list[AssessmentAttempt]] = relationship(
        back_populates="task", cascade="all, delete-orphan", passive_deletes=True
    )


class AttemptResumeOutbox(Base):
    """Transactional request to resume a student graph after scoring."""

    __tablename__ = "attempt_resume_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'published')",
            name="ck_attempt_resume_outbox_status",
        ),
        Index("ix_attempt_resume_outbox_pending", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    attempt_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("assessment_attempts.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("content_versions.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class Exercise(UUIDTimestampMixin, Base):
    """One immutable, content-version-associated assessment question."""

    __tablename__ = "exercises"
    __table_args__ = (
        CheckConstraint("max_score > 0", name="ck_exercises_max_score_positive"),
        Index("ix_exercises_task", "task_id"),
    )

    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    exercise_type: Mapped[ExerciseType] = mapped_column(
        Enum(
            ExerciseType,
            name="exercise_type",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    standard_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    rubric: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    knowledge_point: Mapped[str] = mapped_column(String(200), nullable=False)
    max_score: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    task: Mapped[Task] = relationship(back_populates="exercises")
    answers: Mapped[list[Answer]] = relationship(back_populates="exercise")


class WrongBookEntry(UUIDTimestampMixin, Base):
    """学生明确选择保存的一道错题。"""

    __tablename__ = "wrong_book_entries"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "exercise_id", name="uq_wrong_book_student_exercise"
        ),
        Index("ix_wrong_book_student_created", "student_id", "created_at"),
    )

    student_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    exercise_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("exercises.id", ondelete="CASCADE"), nullable=False
    )
    source_task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )


class AssessmentAttempt(UUIDTimestampMixin, Base):
    """One atomic, payload-bound submission of all exercises in a task."""

    __tablename__ = "assessment_attempts"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "student_id",
            "idempotency_key",
            name="uq_assessment_attempts_task_student_key",
        ),
        UniqueConstraint(
            "task_id",
            "student_id",
            "round_number",
            name="uq_assessment_attempts_task_student_round",
        ),
        CheckConstraint(
            "round_number > 0", name="ck_assessment_attempts_round_positive"
        ),
        CheckConstraint(
            "total_score >= 0 AND total_score <= total_possible",
            name="ck_assessment_attempts_score_range",
        ),
        CheckConstraint(
            "total_possible > 0", name="ck_assessment_attempts_possible_positive"
        ),
        CheckConstraint(
            "error_rate >= 0 AND error_rate <= 1",
            name="ck_assessment_attempts_error_rate_range",
        ),
        Index("ix_assessment_attempts_student_submitted", "student_id", "submitted_at"),
    )

    task_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    total_score: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total_possible: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    error_rate: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    task: Mapped[Task] = relationship(back_populates="attempts")
    student: Mapped[User] = relationship()
    answers: Mapped[list[Answer]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan", passive_deletes=True
    )
    weaknesses: Mapped[list[Weakness]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan", passive_deletes=True
    )


class Answer(UUIDTimestampMixin, Base):
    """A server-scored response with its criterion-level evidence."""

    __tablename__ = "answers"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id", "exercise_id", name="uq_answers_attempt_exercise"
        ),
        CheckConstraint("score >= 0", name="ck_answers_score_nonnegative"),
        CheckConstraint("possible > 0", name="ck_answers_possible_positive"),
        CheckConstraint("score <= possible", name="ck_answers_score_within_possible"),
    )

    attempt_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("assessment_attempts.id", ondelete="CASCADE"), nullable=False
    )
    exercise_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("exercises.id", ondelete="RESTRICT"), nullable=False
    )
    response: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    possible: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    scoring_method: Mapped[ScoringMethod] = mapped_column(
        Enum(
            ScoringMethod,
            name="scoring_method",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    criterion_evidence: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)

    attempt: Mapped[AssessmentAttempt] = relationship(back_populates="answers")
    exercise: Mapped[Exercise] = relationship(back_populates="answers")


class Weakness(UUIDTimestampMixin, Base):
    """A deterministic below-threshold knowledge-point aggregate."""

    __tablename__ = "weaknesses"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id", "knowledge_point", name="uq_weaknesses_attempt_point"
        ),
        CheckConstraint("earned >= 0", name="ck_weaknesses_earned_nonnegative"),
        CheckConstraint("possible > 0", name="ck_weaknesses_possible_positive"),
        CheckConstraint("earned <= possible", name="ck_weaknesses_score_range"),
        CheckConstraint(
            "score_ratio >= 0 AND score_ratio <= 1 AND earned * 5 < possible * 3",
            name="ck_weaknesses_ratio_range",
        ),
    )

    attempt_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("assessment_attempts.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_point: Mapped[str] = mapped_column(String(200), nullable=False)
    earned: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    possible: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    score_ratio: Mapped[Decimal] = mapped_column(Numeric(16, 14), nullable=False)
    remediation: Mapped[str] = mapped_column(Text, nullable=False)

    attempt: Mapped[AssessmentAttempt] = relationship(back_populates="weaknesses")
