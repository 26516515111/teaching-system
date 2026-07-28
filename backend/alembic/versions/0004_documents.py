"""Create safely stored course documents and ingestion state.

Revision ID: 0004_documents
Revises: 0003_courses
Create Date: 2026-07-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_documents"
down_revision: str | None = "0003_courses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    document_state = postgresql.ENUM(
        "pending", "processing", "ready", "failed", name="document_state"
    )
    document_state.create(op.get_bind(), checkfirst=True)
    state_column = postgresql.ENUM(
        "pending",
        "processing",
        "ready",
        "failed",
        name="document_state",
        create_type=False,
    )
    op.create_table(
        "documents",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("uploader_id", sa.Uuid(), nullable=False),
        sa.Column("original_filename", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=160), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("state", state_column, nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploader_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_documents_content_hash", "documents", ["content_hash"], unique=False
    )
    op.create_index(
        "ix_documents_storage_key", "documents", ["storage_key"], unique=False
    )
    op.create_index(
        "ix_documents_course_state",
        "documents",
        ["course_id", "state"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_documents_course_state", table_name="documents")
    op.drop_index("ix_documents_storage_key", table_name="documents", if_exists=True)
    op.drop_index("ix_documents_content_hash", table_name="documents")
    op.drop_table("documents")
    postgresql.ENUM(name="document_state").drop(op.get_bind(), checkfirst=True)
