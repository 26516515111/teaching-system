"""Create teacher-owned courses and unique student memberships.

Revision ID: 0003_courses
Revises: 0002_identity
Create Date: 2026-07-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_courses"
down_revision: str | None = "0002_identity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    membership_status = postgresql.ENUM(
        "active", "removed", name="course_membership_status"
    )
    membership_status.create(op.get_bind(), checkfirst=True)
    membership_column = postgresql.ENUM(
        "active", "removed", name="course_membership_status", create_type=False
    )
    op.create_table(
        "courses",
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("subject", sa.String(length=100), nullable=False),
        sa.Column("grade", sa.String(length=100), nullable=False),
        sa.Column("invite_digest", sa.String(length=64), nullable=False),
        sa.Column("invite_rotated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invite_digest"),
    )
    op.create_index("ix_courses_teacher_id", "courses", ["teacher_id"], unique=False)
    op.create_table(
        "course_memberships",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("status", membership_column, nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "course_id", "student_id", name="uq_course_memberships_course_student"
        ),
    )
    op.create_index(
        "ix_course_memberships_course_id",
        "course_memberships",
        ["course_id"],
        unique=False,
    )
    op.create_index(
        "ix_course_memberships_student_status",
        "course_memberships",
        ["student_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_course_memberships_student_status", table_name="course_memberships"
    )
    op.drop_index("ix_course_memberships_course_id", table_name="course_memberships")
    op.drop_table("course_memberships")
    op.drop_index("ix_courses_teacher_id", table_name="courses")
    op.drop_table("courses")
    postgresql.ENUM(name="course_membership_status").drop(
        op.get_bind(), checkfirst=True
    )
