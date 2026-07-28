"""Add durable task runtime, dispatch outbox, deliveries, and progress events.

Revision ID: 0009_tasks_outbox
Revises: 0008_artifacts
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_tasks_outbox"
down_revision: str | None = "0008_artifacts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_resume_outbox_pending", "resume_outbox_events", type_="check"
    )
    op.create_check_constraint(
        "ck_resume_outbox_pending",
        "resume_outbox_events",
        "status IN ('pending', 'published')",
    )
    op.drop_constraint("ck_tasks_known_status", "tasks", type_="check")
    op.create_check_constraint(
        "ck_tasks_known_status",
        "tasks",
        "status IN ('draft', 'queued', 'running', 'waiting_answer', "
        "'waiting_approval', 'completed', 'failed', 'needs_attention')",
    )
    op.add_column("tasks", sa.Column("course_id", sa.Uuid(), nullable=True))
    op.add_column("tasks", sa.Column("task_type", sa.String(32), nullable=True))
    op.add_column("tasks", sa.Column("thread_id", sa.String(100), nullable=True))
    op.add_column(
        "tasks", sa.Column("input_snapshot", postgresql.JSONB(), nullable=True)
    )
    op.add_column("tasks", sa.Column("error", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_tasks_course_id",
        "tasks",
        "courses",
        ["course_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint("uq_tasks_thread_id", "tasks", ["thread_id"])
    op.create_check_constraint(
        "ck_tasks_role_task_type",
        "tasks",
        "task_type IS NULL OR "
        "(owner_role = 'student' AND task_type = 'student_review') "
        "OR (owner_role = 'teacher' AND task_type = 'teacher_prep')",
    )
    op.create_check_constraint(
        "ck_tasks_input_snapshot_size",
        "tasks",
        "input_snapshot IS NULL OR octet_length(input_snapshot::text) <= 262144",
    )

    op.create_table(
        "task_dispatch_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("delivery_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'publishing', 'published')",
            name="ck_task_dispatch_outbox_status",
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("delivery_id"),
        sa.UniqueConstraint("task_id"),
    )
    op.create_index(
        "ix_task_dispatch_outbox_pending",
        "task_dispatch_outbox",
        ["status", "created_at"],
    )
    op.create_table(
        "task_deliveries",
        sa.Column("delivery_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("resume_event_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed')",
            name="ck_task_deliveries_status",
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("delivery_id"),
        sa.UniqueConstraint("resume_event_id", name="uq_task_deliveries_resume_event"),
    )
    op.create_index(
        "ix_task_deliveries_task_created",
        "task_deliveries",
        ["task_id", "created_at"],
    )
    op.create_table(
        "task_progress_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(100), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("event_id > 0", name="ck_task_progress_event_positive"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", "event_id", name="uq_task_progress_events_task_event"
        ),
    )
    op.create_index(
        "ix_task_progress_events_task_event",
        "task_progress_events",
        ["task_id", "event_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_task_progress_events_task_event", table_name="task_progress_events"
    )
    op.drop_table("task_progress_events")
    op.drop_index("ix_task_deliveries_task_created", table_name="task_deliveries")
    op.drop_table("task_deliveries")
    op.drop_index("ix_task_dispatch_outbox_pending", table_name="task_dispatch_outbox")
    op.drop_table("task_dispatch_outbox")
    op.execute("UPDATE resume_outbox_events SET status = 'pending'")
    op.drop_constraint(
        "ck_resume_outbox_pending", "resume_outbox_events", type_="check"
    )
    op.create_check_constraint(
        "ck_resume_outbox_pending", "resume_outbox_events", "status = 'pending'"
    )
    op.drop_constraint("ck_tasks_input_snapshot_size", "tasks", type_="check")
    op.drop_constraint("ck_tasks_role_task_type", "tasks", type_="check")
    op.drop_constraint("uq_tasks_thread_id", "tasks", type_="unique")
    op.drop_constraint("fk_tasks_course_id", "tasks", type_="foreignkey")
    op.drop_column("tasks", "error")
    op.drop_column("tasks", "input_snapshot")
    op.drop_column("tasks", "thread_id")
    op.drop_column("tasks", "task_type")
    op.drop_column("tasks", "course_id")
    op.execute(
        "UPDATE tasks SET status = 'draft' WHERE status IN "
        "('queued', 'running', 'failed', 'needs_attention')"
    )
    op.drop_constraint("ck_tasks_known_status", "tasks", type_="check")
    op.create_check_constraint(
        "ck_tasks_known_status",
        "tasks",
        "status IN ('draft', 'waiting_answer', 'waiting_approval', 'completed')",
    )
