"""Add owner-auditable soft deletion for preparation tasks.

Revision ID: 0016_task_soft_deletion
Revises: 0015_wrong_book_selection
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_task_soft_deletion"
down_revision: str | None = "0015_wrong_book_selection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tasks", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("tasks", sa.Column("deleted_by_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_tasks_deleted_by_id_users",
        "tasks",
        "users",
        ["deleted_by_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_tasks_soft_delete_metadata",
        "tasks",
        "(deleted_at IS NULL) = (deleted_by_id IS NULL)",
    )
    op.create_index(
        "ix_tasks_owner_active_created",
        "tasks",
        ["owner_id", "owner_role", "deleted_at", "created_at"],
    )
    op.create_index("ix_tasks_deleted_course", "tasks", ["course_id", "deleted_at"])


def downgrade() -> None:
    op.drop_index("ix_tasks_deleted_course", table_name="tasks")
    op.drop_index("ix_tasks_owner_active_created", table_name="tasks")
    op.drop_constraint("ck_tasks_soft_delete_metadata", "tasks", type_="check")
    op.drop_constraint("fk_tasks_deleted_by_id_users", "tasks", type_="foreignkey")
    op.drop_column("tasks", "deleted_by_id")
    op.drop_column("tasks", "deleted_at")
