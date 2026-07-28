"""Add approved artifact metadata.

Revision ID: 0008_artifacts
Revises: 0007_content_approvals
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_artifacts"
down_revision: str | None = "0007_content_approvals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    artifact_format = postgresql.ENUM(
        "markdown", "pdf", "docx", "pptx", name="artifact_format"
    )
    artifact_format.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "artifacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=False),
        sa.Column(
            "format",
            postgresql.ENUM(
                "markdown",
                "pdf",
                "docx",
                "pptx",
                name="artifact_format",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=160), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes > 0", name="ck_artifacts_size_positive"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="ck_artifacts_sha256_hex"),
        sa.ForeignKeyConstraint(
            ["source_version_id"],
            ["content_versions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_version_id", "format", name="uq_artifacts_source_format"
        ),
    )
    op.create_index(
        "ix_artifacts_source_created",
        "artifacts",
        ["source_version_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_artifacts_source_created", table_name="artifacts", if_exists=True)
    op.drop_table("artifacts", if_exists=True)
    postgresql.ENUM(name="artifact_format").drop(op.get_bind(), checkfirst=True)
