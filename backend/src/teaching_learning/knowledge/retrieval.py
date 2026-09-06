"""Course-scoped vector retrieval for workflow prompt context."""

from __future__ import annotations

import json
from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.providers.embeddings import (
    EmbeddingProvider,
    validate_embedding_batch,
)

DEFAULT_TOP_K = 12
DEFAULT_MAX_CHUNK_CHARS = 6_000
DEFAULT_MAX_TOTAL_CHARS = 48_000


def _query_from_task_input(task_input: Mapping[str, object]) -> str:
    for key in ("learning_goal", "topic"):
        value = task_input.get(key)
        if isinstance(value, str) and (normalized := " ".join(value.split())):
            return normalized[:2_000]
    return ""


def _source_heading(document: Document, chunk: DocumentChunk) -> str:
    location = json.dumps(
        chunk.source_location,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return f"{document.original_filename} | chunk {chunk.ordinal + 1} | {location}"


async def retrieve_course_sections(
    *,
    session: AsyncSession,
    course_id: UUID,
    query: str,
    embedding_provider: EmbeddingProvider,
    top_k: int = DEFAULT_TOP_K,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    max_total_chars: int = DEFAULT_MAX_TOTAL_CHARS,
    document_ids: list[UUID] | None = None,
) -> list[dict[str, str]]:
    """Return bounded nearest chunks from ready documents in one course."""

    # 检索只读取 READY 文档，并限制返回片段数量和总字符数，
    # 避免把未经入库完成的内容或过大的上下文直接交给工作流/LLM。
    normalized_query = " ".join(query.split())
    if not normalized_query:
        return []
    if top_k <= 0 or max_chunk_chars <= 0 or max_total_chars <= 0:
        raise ValueError("retrieval_limits_must_be_positive")

    raw_vectors = await embedding_provider.embed([normalized_query])
    query_vector = validate_embedding_batch(
        [normalized_query],
        raw_vectors,
        expected_dimension=embedding_provider.dimension,
    )[0]
    statement = (
        select(DocumentChunk, Document)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            Document.course_id == course_id,
            Document.state == DocumentState.READY,
        )
    )
    if document_ids is not None:
        if not document_ids:
            return []
        statement = statement.where(Document.id.in_(document_ids))
    rows = (
        await session.execute(
            statement.order_by(
                DocumentChunk.embedding.cosine_distance(query_vector)
            ).limit(top_k)
        )
    ).all()

    sections: list[dict[str, str]] = []
    remaining = max_total_chars
    for chunk, document in rows:
        body = chunk.text.strip()[: min(max_chunk_chars, remaining)]
        if not body:
            continue
        sections.append(
            {
                "heading": _source_heading(document, chunk),
                "body": body,
            }
        )
        remaining -= len(body)
        if remaining == 0:
            break
    return sections


async def enrich_task_input_with_retrieval(
    *,
    session: AsyncSession,
    course_id: UUID,
    task_input: Mapping[str, object],
    embedding_provider: EmbeddingProvider,
) -> dict[str, object]:
    """Append retrieved course context without mutating user-supplied input."""

    # 检索结果追加到任务快照后，父图的 understanding 节点会把它们统一转换为
    # course_chunks/source_sections，再决定是否需要联网研究。
    enriched = dict(task_input)
    query = _query_from_task_input(task_input)
    if not query:
        return enriched
    retrieved = await retrieve_course_sections(
        session=session,
        course_id=course_id,
        query=query,
        embedding_provider=embedding_provider,
    )
    existing = task_input.get("source_sections")
    supplied_sections = list(existing) if isinstance(existing, list) else []
    enriched["source_sections"] = [*supplied_sections, *retrieved]
    return enriched
