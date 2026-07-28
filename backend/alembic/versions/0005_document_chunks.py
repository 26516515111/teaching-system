"""Create source-traceable pgvector document chunks.

Revision ID: 0005_document_chunks
Revises: 0004_documents
Create Date: 2026-07-14
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_document_chunks"
down_revision: str | None = "0004_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents", sa.Column("active_ingestion_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "documents", sa.Column("ingestion_fingerprint", sa.String(64), nullable=True)
    )
    op.create_table(
        "document_chunks",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "source_location", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=1536), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "ordinal >= 0", name="ck_document_chunks_ordinal_nonnegative"
        ),
        sa.CheckConstraint(
            "length(btrim(text)) > 0", name="ck_document_chunks_text_nonempty"
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id", "ordinal", name="uq_document_chunks_document_ordinal"
        ),
    )
    op.create_index(
        "ix_document_chunks_document_hash",
        "document_chunks",
        ["document_id", "content_hash"],
        unique=False,
    )
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_chunks_embedding_hnsw",
        table_name="document_chunks",
        if_exists=True,
    )
    op.drop_index(
        "ix_document_chunks_document_hash",
        table_name="document_chunks",
        if_exists=True,
    )
    op.drop_table("document_chunks", if_exists=True)
    op.drop_column("documents", "ingestion_fingerprint", if_exists=True)
    op.drop_column("documents", "active_ingestion_id", if_exists=True)
