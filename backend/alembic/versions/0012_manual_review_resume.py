"""Add manual-review task rerun outbox.

Revision ID: 0012_manual_review_resume
Revises: 0011_embedding_dimension_4096
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_manual_review_resume"
down_revision: str | None = "0011_embedding_dimension_4096"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "manual_review_resume_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("feedback", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'published')",
            name="ck_manual_review_resume_outbox_status",
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id",
            "actor_id",
            "idempotency_key",
            name="uq_manual_review_resume_idempotency",
        ),
    )
    op.create_index(
        "ix_manual_review_resume_pending",
        "manual_review_resume_outbox",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_manual_review_resume_pending",
        table_name="manual_review_resume_outbox",
    )
    op.drop_table("manual_review_resume_outbox")
