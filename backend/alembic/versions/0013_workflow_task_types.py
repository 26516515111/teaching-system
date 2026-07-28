"""Allow all role-specific V2 workflow task types.

Revision ID: 0013_workflow_task_types
Revises: 0012_manual_review_resume
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_workflow_task_types"
down_revision: str | None = "0012_manual_review_resume"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_tasks_role_task_type", "tasks", type_="check")
    op.create_check_constraint(
        "ck_tasks_role_task_type",
        "tasks",
        "task_type IS NULL OR "
        "(owner_role = 'student' AND task_type IN "
        "('student_review', 'review_material', 'teacher_homework', "
        "'self_exercise')) OR "
        "(owner_role = 'teacher' AND task_type IN "
        "('teacher_prep', 'lesson_plan', 'teacher_exercise'))",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE tasks SET task_type = CASE "
        "WHEN owner_role = 'student' THEN 'student_review' "
        "WHEN owner_role = 'teacher' THEN 'teacher_prep' END "
        "WHERE task_type NOT IN ('student_review', 'teacher_prep')"
    )
    op.drop_constraint("ck_tasks_role_task_type", "tasks", type_="check")
    op.create_check_constraint(
        "ck_tasks_role_task_type",
        "tasks",
        "task_type IS NULL OR "
        "(owner_role = 'student' AND task_type = 'student_review') OR "
        "(owner_role = 'teacher' AND task_type = 'teacher_prep')",
    )
