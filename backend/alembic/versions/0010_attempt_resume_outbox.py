"""Add transactional student-attempt resume outbox.

Revision ID: 0010_attempt_resume_outbox
Revises: 0009_tasks_outbox
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_attempt_resume_outbox"
down_revision: str | None = "0009_tasks_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "attempt_resume_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'published')",
            name="ck_attempt_resume_outbox_status",
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["assessment_attempts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("attempt_id"),
    )
    op.create_index(
        "ix_attempt_resume_outbox_pending",
        "attempt_resume_outbox",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_attempt_resume_outbox_pending", table_name="attempt_resume_outbox"
    )
    op.drop_table("attempt_resume_outbox")
