"""Add Agent Memory business facts without copying checkpoint state.

Revision ID: 0017_agent_memory_business_facts
Revises: 0016_task_soft_deletion
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017_agent_memory_business_facts"
down_revision: str | None = "0016_task_soft_deletion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("tenant_id", sa.Uuid(), nullable=True))
    op.execute(
        "UPDATE users SET tenant_id = "
        "'00000000-0000-4000-8000-000000000001'::uuid "
        "WHERE tenant_id IS NULL"
    )
    op.alter_column("users", "tenant_id", nullable=False)
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])
    op.create_unique_constraint("uq_tasks_id_owner_id", "tasks", ["id", "owner_id"])
    op.add_column("tasks", sa.Column("active_branch_id", sa.Uuid(), nullable=True))
    op.create_table(
        "task_branches",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("branch_no", sa.Integer(), nullable=False),
        sa.Column("parent_branch_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("fork_checkpoint_ns", sa.String(255), nullable=True),
        sa.Column("fork_checkpoint_id", sa.String(255), nullable=True),
        sa.Column("runtime_revision", sa.String(100), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["task_id", "parent_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_branches_parent_same_task",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("task_id", "branch_no", name="uq_task_branches_number"),
        sa.UniqueConstraint("task_id", "id", name="uq_task_branches_task_id_id"),
        sa.CheckConstraint("branch_no > 0", name="ck_task_branches_number_positive"),
    )
    op.create_table(
        "task_feedback",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("rating", sa.String(16), nullable=False),
        sa.Column("target_kind", sa.String(32), nullable=False),
        sa.Column("target_ref", sa.String(255), nullable=False),
        sa.Column("result_fingerprint", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("episode_id", sa.Uuid(), nullable=False),
        sa.Column("profile_update_status", sa.String(32), nullable=False),
        sa.Column("profile_revision", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["task_id", "branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_feedback_branch_same_task",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "actor_id", "idempotency_key", name="uq_task_feedback_actor_key"
        ),
        sa.UniqueConstraint(
            "task_id",
            "branch_id",
            "actor_id",
            "target_kind",
            "target_ref",
            name="uq_task_feedback_target",
        ),
        sa.UniqueConstraint(
            "task_id",
            "branch_id",
            "actor_id",
            "target_kind",
            "result_fingerprint",
            name="uq_task_feedback_result_fingerprint",
        ),
        sa.CheckConstraint(
            "rating IN ('positive', 'negative')", name="ck_task_feedback_rating"
        ),
    )
    op.create_table(
        "task_rollback_requests",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("source_branch_id", sa.Uuid(), nullable=False),
        sa.Column("new_branch_id", sa.Uuid(), nullable=False),
        sa.Column("target_thread_id", sa.String(100), nullable=False),
        sa.Column("target_checkpoint_ns", sa.String(255), nullable=False),
        sa.Column("target_checkpoint_id", sa.String(255), nullable=False),
        sa.Column("mode", sa.String(32), nullable=False),
        sa.Column("input_patch", postgresql.JSONB(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("runtime_revision", sa.String(100), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["task_id", "source_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_rollback_source_same_task",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["task_id", "new_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_rollback_new_same_task",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "task_id", "actor_id", "idempotency_key", name="uq_task_rollback_key"
        ),
        sa.CheckConstraint("mode IN ('replay', 'patch')", name="ck_task_rollback_mode"),
    )
    op.create_table(
        "memory_work_outbox",
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("feedback_id", sa.Uuid(), nullable=True),
        sa.Column("rollback_request_id", sa.Uuid(), nullable=True),
        sa.Column("depends_on_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_key", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["feedback_id"], ["task_feedback.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["rollback_request_id"],
            ["task_rollback_requests.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["depends_on_id"], ["memory_work_outbox.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("dedupe_key", name="uq_memory_work_outbox_dedupe"),
    )
    op.create_index(
        "ix_memory_work_outbox_pending",
        "memory_work_outbox",
        ["status", "next_attempt_at"],
    )
    op.execute("""
        INSERT INTO task_branches (id, task_id, branch_no, reason, status,
            runtime_revision, created_by_id, created_at, updated_at)
        SELECT gen_random_uuid(), id, 1, 'initial',
            CASE WHEN status = 'failed' THEN 'failed'
                 WHEN status = 'completed' THEN 'completed' ELSE 'active' END,
            CASE WHEN input_snapshot->>'workflow_architecture_version' = '2'
                 THEN 'v2' ELSE 'legacy' END,
            owner_id, created_at, updated_at FROM tasks
    """)
    op.execute("""
        UPDATE tasks SET active_branch_id = task_branches.id FROM task_branches
        WHERE task_branches.task_id = tasks.id AND task_branches.branch_no = 1
    """)
    op.create_foreign_key(
        "fk_tasks_active_branch",
        "tasks",
        "task_branches",
        ["id", "active_branch_id"],
        ["task_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_tasks_active_branch", "tasks", type_="foreignkey")
    op.drop_table("memory_work_outbox")
    op.drop_table("task_rollback_requests")
    op.drop_table("task_feedback")
    op.drop_table("task_branches")
    op.drop_column("tasks", "active_branch_id")
    op.drop_constraint("uq_tasks_id_owner_id", "tasks", type_="unique")
    op.drop_index("ix_users_tenant_id", table_name="users")
    op.drop_column("users", "tenant_id")
