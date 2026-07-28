"""Create exercises, attempts, scoring evidence, and weaknesses.

Revision ID: 0006_assessments
Revises: 0005_document_chunks
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_assessments"
down_revision: str | None = "0005_document_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> tuple[sa.Column[object], sa.Column[object], sa.Column[object]]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    exercise_type = postgresql.ENUM("objective", "subjective", name="exercise_type")
    exercise_type.create(op.get_bind(), checkfirst=True)
    scoring_method = postgresql.ENUM("rule", "rubric", name="scoring_method")
    scoring_method.create(op.get_bind(), checkfirst=True)
    exercise_type_column = postgresql.ENUM(
        "objective", "subjective", name="exercise_type", create_type=False
    )
    scoring_method_column = postgresql.ENUM(
        "rule", "rubric", name="scoring_method", create_type=False
    )

    op.create_table(
        "tasks",
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'waiting_answer', 'completed')",
            name="ck_tasks_known_status",
        ),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tasks_student_status", "tasks", ["student_id", "status"], unique=False
    )

    op.create_table(
        "exercises",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("exercise_type", exercise_type_column, nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("standard_answer", sa.Text(), nullable=True),
        sa.Column("rubric", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("knowledge_point", sa.String(length=200), nullable=False),
        sa.Column("max_score", sa.Numeric(precision=10, scale=2), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("max_score > 0", name="ck_exercises_max_score_positive"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exercises_task", "exercises", ["task_id"], unique=False)

    op.create_table(
        "assessment_attempts",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_score", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("total_possible", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("error_rate", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "error_rate >= 0 AND error_rate <= 1",
            name="ck_assessment_attempts_error_rate_range",
        ),
        sa.CheckConstraint(
            "total_possible > 0", name="ck_assessment_attempts_possible_positive"
        ),
        sa.CheckConstraint(
            "round_number > 0", name="ck_assessment_attempts_round_positive"
        ),
        sa.CheckConstraint(
            "total_score >= 0 AND total_score <= total_possible",
            name="ck_assessment_attempts_score_range",
        ),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id",
            "student_id",
            "idempotency_key",
            name="uq_assessment_attempts_task_student_key",
        ),
        sa.UniqueConstraint(
            "task_id",
            "student_id",
            "round_number",
            name="uq_assessment_attempts_task_student_round",
        ),
    )
    op.create_index(
        "ix_assessment_attempts_student_submitted",
        "assessment_attempts",
        ["student_id", "submitted_at"],
        unique=False,
    )

    op.create_table(
        "answers",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("exercise_id", sa.Uuid(), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("score", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("possible", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("scoring_method", scoring_method_column, nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "criterion_evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint("possible > 0", name="ck_answers_possible_positive"),
        sa.CheckConstraint("score >= 0", name="ck_answers_score_nonnegative"),
        sa.CheckConstraint(
            "score <= possible", name="ck_answers_score_within_possible"
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["assessment_attempts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attempt_id", "exercise_id", name="uq_answers_attempt_exercise"
        ),
    )

    op.create_table(
        "weaknesses",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_point", sa.String(length=200), nullable=False),
        sa.Column("earned", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("possible", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("score_ratio", sa.Numeric(precision=16, scale=14), nullable=False),
        sa.Column("remediation", sa.Text(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("earned >= 0", name="ck_weaknesses_earned_nonnegative"),
        sa.CheckConstraint("possible > 0", name="ck_weaknesses_possible_positive"),
        sa.CheckConstraint(
            "score_ratio >= 0 AND score_ratio <= 1 AND earned * 5 < possible * 3",
            name="ck_weaknesses_ratio_range",
        ),
        sa.CheckConstraint("earned <= possible", name="ck_weaknesses_score_range"),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["assessment_attempts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "attempt_id", "knowledge_point", name="uq_weaknesses_attempt_point"
        ),
    )


def downgrade() -> None:
    op.drop_table("weaknesses", if_exists=True)
    op.drop_table("answers", if_exists=True)
    op.drop_index(
        "ix_assessment_attempts_student_submitted",
        table_name="assessment_attempts",
        if_exists=True,
    )
    op.drop_table("assessment_attempts", if_exists=True)
    op.drop_index("ix_exercises_task", table_name="exercises", if_exists=True)
    op.drop_table("exercises", if_exists=True)
    op.drop_index("ix_tasks_student_status", table_name="tasks", if_exists=True)
    op.drop_table("tasks", if_exists=True)
    postgresql.ENUM(name="scoring_method").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="exercise_type").drop(op.get_bind(), checkfirst=True)
