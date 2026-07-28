"""Add durable wrong-book selection and entries.

Revision ID: 0015_wrong_book_selection
Revises: 0014_exercise_set_content
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015_wrong_book_selection"
down_revision: str | None = "0014_exercise_set_content"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 错题条目和恢复 outbox 同时发布，保证 API 接受选择后事件不会丢失。
    op.create_table(
        "wrong_book_entries",
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("exercise_id", sa.Uuid(), nullable=False),
        sa.Column("source_task_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id", "exercise_id", name="uq_wrong_book_student_exercise"
        ),
    )
    op.create_index(
        "ix_wrong_book_student_created",
        "wrong_book_entries",
        ["student_id", "created_at"],
    )
    op.create_table(
        "wrong_book_selection_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column(
            "selected_wrong_question_ids", postgresql.JSONB(), nullable=False
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'published')",
            name="ck_wrong_book_selection_outbox_status",
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id",
            "actor_id",
            "idempotency_key",
            name="uq_wrong_book_selection_idempotency",
        ),
    )
    op.create_index(
        "ix_wrong_book_selection_pending",
        "wrong_book_selection_outbox",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_wrong_book_selection_pending", table_name="wrong_book_selection_outbox"
    )
    op.drop_table("wrong_book_selection_outbox")
    op.drop_index("ix_wrong_book_student_created", table_name="wrong_book_entries")
    op.drop_table("wrong_book_entries")
