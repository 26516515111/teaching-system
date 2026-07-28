"""文档摄取 worker 的批处理入口。"""

from __future__ import annotations

from sqlalchemy import select

from teaching_learning.db import get_sessionmaker
from teaching_learning.knowledge.models import Document, DocumentState
from teaching_learning.providers.embeddings import EmbeddingProvider
from teaching_learning.providers.storage import ObjectStorage
from teaching_learning.workflows.common.capabilities.ingestion_graph import (
    IngestionDependencies,
    build_ingestion_graph,
)


async def process_pending_documents(
    *,
    storage: ObjectStorage,
    embedding_provider: EmbeddingProvider,
    batch_size: int = 10,
) -> int:
    """锁定一批待处理文档并逐个运行摄取能力图。"""

    # 输入基础设施 adapter 和批量上限；输出处理数量；下一跳由 Celery 周期调度。
    processed = 0
    async with get_sessionmaker()() as session:
        document_ids = list(
            await session.scalars(
                select(Document.id)
                .where(Document.state == DocumentState.PENDING)
                .order_by(Document.created_at, Document.id)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for document_id in document_ids:
            await build_ingestion_graph(
                IngestionDependencies(
                    session=session,
                    storage=storage,
                    embedding_provider=embedding_provider,
                )
            ).ainvoke({"document_id": document_id})
            processed += 1
    return processed
