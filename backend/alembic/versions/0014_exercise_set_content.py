"""Add the immutable exercise-set content type.

Revision ID: 0014_exercise_set_content
Revises: 0013_workflow_task_types
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014_exercise_set_content"
down_revision: str | None = "0013_workflow_task_types"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # PostgreSQL enum 新值必须先发布，题目集版本随后才能安全写入。
    op.execute("ALTER TYPE content_type ADD VALUE IF NOT EXISTS 'exercise_set'")


def downgrade() -> None:
    # 已存题目版本不能无损降级；保留 enum 值不会影响旧代码读取其他类型。
    pass
