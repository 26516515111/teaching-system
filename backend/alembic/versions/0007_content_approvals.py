"""Create immutable content versions and role-owned approval evidence.

Revision ID: 0007_content_approvals
Revises: 0006_assessments
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_content_approvals"
down_revision: str | None = "0006_assessments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    user_role = postgresql.ENUM(
        "teacher", "student", name="user_role", create_type=False
    )
    op.drop_constraint("ck_tasks_known_status", "tasks", type_="check")
    op.drop_constraint("tasks_student_id_fkey", "tasks", type_="foreignkey")
    op.alter_column("tasks", "student_id", existing_type=sa.Uuid(), nullable=True)
    op.create_foreign_key(
        "tasks_student_id_fkey",
        "tasks",
        "users",
        ["student_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column("tasks", sa.Column("owner_id", sa.Uuid(), nullable=True))
    op.add_column("tasks", sa.Column("owner_role", user_role, nullable=True))
    op.execute(
        "UPDATE tasks SET owner_id = student_id, owner_role = 'student'::user_role"
    )
    op.alter_column("tasks", "owner_id", existing_type=sa.Uuid(), nullable=False)
    op.alter_column("tasks", "owner_role", existing_type=user_role, nullable=False)
    op.create_foreign_key(
        "tasks_owner_id_fkey",
        "tasks",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_tasks_known_status",
        "tasks",
        "status IN ('draft', 'waiting_answer', 'waiting_approval', 'completed')",
    )
    op.create_check_constraint(
        "ck_tasks_owner_role_consistent",
        "tasks",
        "(owner_role = 'student' AND student_id = owner_id) OR "
        "(owner_role = 'teacher' AND student_id IS NULL)",
    )
    op.create_index(
        "ix_tasks_owner_status",
        "tasks",
        ["owner_id", "owner_role", "status"],
        unique=False,
    )

    content_type = postgresql.ENUM(
        "student_review", "teacher_material", name="content_type"
    )
    content_type.create(op.get_bind(), checkfirst=True)
    content_type_column = postgresql.ENUM(
        "student_review",
        "teacher_material",
        name="content_type",
        create_type=False,
    )
    op.create_table(
        "content_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_type", content_type_column, nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("parent_version_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "octet_length(content::text) <= 262144",
            name="ck_content_versions_content_size",
        ),
        sa.CheckConstraint(
            "version_number > 0", name="ck_content_versions_number_positive"
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "task_id", name="uq_content_versions_id_task"),
        sa.UniqueConstraint(
            "task_id", "version_number", name="uq_content_versions_task_number"
        ),
    )
    op.create_foreign_key(
        "fk_content_versions_parent_same_task",
        "content_versions",
        "content_versions",
        ["parent_version_id", "task_id"],
        ["id", "task_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_content_versions_task_created",
        "content_versions",
        ["task_id", "created_at"],
        unique=False,
    )
    op.execute(
        """
        INSERT INTO content_versions (
            id, task_id, version_number, content_type, content, parent_version_id,
            created_at
        )
        SELECT
            version_id,
            id,
            1,
            'student_review'::content_type,
            '{"audience":"student","title":"Assessment content",'
            '"sections":[{"heading":"Assessment",'
            '"body":"Legacy assessment content."}]}'::jsonb,
            NULL,
            created_at
        FROM tasks
        WHERE version_id IS NOT NULL
        """
    )
    op.create_foreign_key(
        "tasks_version_id_fkey",
        "tasks",
        "content_versions",
        ["version_id", "id"],
        ["id", "task_id"],
        ondelete="RESTRICT",
    )
    op.execute(
        """
        CREATE FUNCTION reject_content_version_update() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'content_versions_are_immutable'
                USING ERRCODE = '23514';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_content_versions_immutable
        BEFORE UPDATE OR DELETE ON content_versions
        FOR EACH ROW EXECUTE FUNCTION reject_content_version_update()
        """
    )

    approval_decision = postgresql.ENUM(
        "approved", "rejected", name="approval_decision"
    )
    approval_decision.create(op.get_bind(), checkfirst=True)
    approval_decision_column = postgresql.ENUM(
        "approved", "rejected", name="approval_decision", create_type=False
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("content_version_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), nullable=False),
        sa.Column("decision", approval_decision_column, nullable=False),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "feedback IS NULL OR length(feedback) <= 4000",
            name="ck_approvals_feedback_size",
        ),
        sa.CheckConstraint(
            "(decision = 'rejected' AND feedback IS NOT NULL "
            "AND length(btrim(feedback)) > 0) OR decision = 'approved'",
            name="ck_approvals_rejection_feedback",
        ),
        sa.ForeignKeyConstraint(
            ["content_version_id", "task_id"],
            ["content_versions.id", "content_versions.task_id"],
            name="fk_approvals_version_same_task",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id",
            "reviewer_id",
            "idempotency_key",
            name="uq_approvals_task_reviewer_key",
        ),
        sa.UniqueConstraint(
            "task_id",
            "content_version_id",
            "reviewer_id",
            name="uq_approvals_task_version_reviewer",
        ),
    )
    op.create_index(
        "ix_approvals_task_decided",
        "approvals",
        ["task_id", "decided_at"],
        unique=False,
    )
    op.execute(
        """
        CREATE FUNCTION reject_approval_evidence_update() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'approval_evidence_is_immutable'
                USING ERRCODE = '23514';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_approvals_immutable
        BEFORE UPDATE OR DELETE ON approvals
        FOR EACH ROW EXECUTE FUNCTION reject_approval_evidence_update()
        """
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("content_version_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("result", sa.String(length=32), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "octet_length(metadata::text) <= 4096",
            name="ck_audit_events_metadata_size",
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["approval_id"], ["approvals.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("approval_id"),
    )
    op.create_index(
        "ix_audit_events_task_occurred",
        "audit_events",
        ["task_id", "occurred_at"],
        unique=False,
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_immutable
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION reject_approval_evidence_update()
        """
    )

    op.create_table(
        "resume_outbox_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("content_version_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("event_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status = 'pending'", name="ck_resume_outbox_pending"),
        sa.CheckConstraint(
            "octet_length(payload::text) <= 8192",
            name="ck_resume_outbox_payload_size",
        ),
        sa.ForeignKeyConstraint(["approval_id"], ["approvals.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["content_version_id"], ["content_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("approval_id"),
        sa.UniqueConstraint("event_key"),
    )
    op.create_index(
        "ix_resume_outbox_status_created",
        "resume_outbox_events",
        ["status", "created_at"],
        unique=False,
    )
    op.execute(
        """
        CREATE TRIGGER trg_resume_outbox_events_no_delete
        BEFORE DELETE ON resume_outbox_events
        FOR EACH ROW EXECUTE FUNCTION reject_approval_evidence_update()
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_resume_outbox_status_created",
        table_name="resume_outbox_events",
        if_exists=True,
    )
    op.drop_table("resume_outbox_events", if_exists=True)
    op.drop_index(
        "ix_audit_events_task_occurred", table_name="audit_events", if_exists=True
    )
    op.drop_table("audit_events", if_exists=True)
    op.drop_index("ix_approvals_task_decided", table_name="approvals", if_exists=True)
    op.drop_table("approvals", if_exists=True)
    op.execute("DROP FUNCTION IF EXISTS reject_approval_evidence_update()")
    postgresql.ENUM(name="approval_decision").drop(op.get_bind(), checkfirst=True)

    op.execute(
        "DROP TRIGGER IF EXISTS trg_content_versions_immutable ON content_versions"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_content_version_update()")
    op.drop_constraint("tasks_version_id_fkey", "tasks", type_="foreignkey")
    op.drop_index(
        "ix_content_versions_task_created",
        table_name="content_versions",
        if_exists=True,
    )
    op.drop_table("content_versions", if_exists=True)
    postgresql.ENUM(name="content_type").drop(op.get_bind(), checkfirst=True)

    op.execute("UPDATE tasks SET status = 'draft' WHERE status = 'waiting_approval'")
    op.execute("UPDATE tasks SET student_id = owner_id WHERE student_id IS NULL")
    op.drop_index("ix_tasks_owner_status", table_name="tasks", if_exists=True)
    op.drop_constraint("ck_tasks_owner_role_consistent", "tasks", type_="check")
    op.drop_constraint("ck_tasks_known_status", "tasks", type_="check")
    op.drop_constraint("tasks_owner_id_fkey", "tasks", type_="foreignkey")
    op.drop_column("tasks", "owner_role")
    op.drop_column("tasks", "owner_id")
    op.drop_constraint("tasks_student_id_fkey", "tasks", type_="foreignkey")
    op.alter_column("tasks", "student_id", existing_type=sa.Uuid(), nullable=False)
    op.create_foreign_key(
        "tasks_student_id_fkey",
        "tasks",
        "users",
        ["student_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_tasks_known_status",
        "tasks",
        "status IN ('draft', 'waiting_answer', 'completed')",
    )
