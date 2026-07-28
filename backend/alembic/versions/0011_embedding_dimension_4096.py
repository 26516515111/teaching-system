"""Use 4096-dimensional embeddings for Qwen3-Embedding-8B."""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_embedding_dimension_4096"
down_revision: str | None = "0010_attempt_resume_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Chunks are derived data. Existing 1536-dimensional vectors cannot be
    # converted to 4096 dimensions, so retain source documents and re-ingest.
    op.drop_index("ix_document_chunks_embedding_hnsw", table_name="document_chunks")
    op.execute("DELETE FROM document_chunks")
    op.execute(
        "UPDATE documents SET state = 'pending', error_summary = NULL, "
        "active_ingestion_id = NULL, ingestion_fingerprint = NULL"
    )
    op.execute(
        "ALTER TABLE document_chunks ALTER COLUMN embedding TYPE vector(4096) "
        "USING NULL::vector(4096)"
    )


def downgrade() -> None:
    op.execute("DELETE FROM document_chunks")
    op.execute(
        "UPDATE documents SET state = 'pending', error_summary = NULL, "
        "active_ingestion_id = NULL, ingestion_fingerprint = NULL"
    )
    op.execute(
        "ALTER TABLE document_chunks ALTER COLUMN embedding TYPE vector(1536) "
        "USING NULL::vector(1536)"
    )
    op.execute(
        "CREATE INDEX ix_document_chunks_embedding_hnsw ON document_chunks "
        "USING hnsw (embedding vector_cosine_ops)"
    )
