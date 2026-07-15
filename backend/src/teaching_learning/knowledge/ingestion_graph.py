"""Retrying LangGraph subgraph for durable document ingestion."""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict
from uuid import UUID

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.knowledge.chunking import ChunkDraft, chunk_blocks
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.knowledge.parsers import (
    DocumentParseError,
    Parser,
    TextBlock,
    parse_document,
)
from teaching_learning.providers.embeddings import (
    EmbeddingBatchError,
    EmbeddingProvider,
    validate_embedding_batch,
)
from teaching_learning.providers.storage import ObjectStorage

Chunker = Callable[..., list[ChunkDraft]]


class IngestionState(TypedDict, total=False):
    """Serializable state carried across ingestion nodes."""

    document_id: UUID
    status: DocumentState
    parse_attempts: int
    error_summary: str | None
    blocks: list[TextBlock]
    chunks: list[ChunkDraft]
    embeddings: list[list[float]]


@dataclass(frozen=True)
class IngestionDependencies:
    """Inject all I/O and transformation dependencies for testable nodes."""

    session: AsyncSession
    storage: ObjectStorage
    embedding_provider: EmbeddingProvider
    parser: Parser = parse_document
    chunker: Chunker = chunk_blocks
    chunk_size: int = 1000
    chunk_overlap: int = 150
    max_parse_attempts: int = 3

    def __post_init__(self) -> None:
        if not 1 <= self.max_parse_attempts <= 3:
            raise ValueError("invalid_parse_attempt_limit")


async def mark_processing_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Durably transition a known document to processing."""

    document = await dependencies.session.get(Document, state["document_id"])
    if document is None:
        await dependencies.session.rollback()
        return {
            "status": DocumentState.FAILED,
            "error_summary": "document_not_found",
        }
    document.state = DocumentState.PROCESSING
    document.error_summary = None
    await dependencies.session.commit()
    return {"status": DocumentState.PROCESSING, "error_summary": None}


async def parse_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Load and parse a document up to the configured three-attempt limit."""

    document = await dependencies.session.get(Document, state["document_id"])
    if document is None:
        await dependencies.session.rollback()
        return {
            "parse_attempts": 0,
            "error_summary": "parse_failed:document_not_found",
        }
    storage_key = document.storage_key
    mime_type = document.mime_type
    await dependencies.session.rollback()
    last_error = "document_parse_failed"
    for attempt in range(1, dependencies.max_parse_attempts + 1):
        try:
            data = dependencies.storage.get_bytes(storage_key)
            blocks = dependencies.parser(data, mime_type)
            if not blocks:
                raise DocumentParseError("document_has_no_extractable_text")
            return {
                "parse_attempts": attempt,
                "blocks": blocks,
                "error_summary": None,
            }
        except DocumentParseError as error:
            last_error = str(error) or "document_parse_failed"
        except Exception:
            last_error = "document_parse_failed"
    return {
        "parse_attempts": dependencies.max_parse_attempts,
        "error_summary": f"parse_failed:{last_error}",
    }


async def chunk_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Convert parsed blocks into stable chunk drafts."""

    try:
        chunks = dependencies.chunker(
            state.get("blocks", []),
            chunk_size=dependencies.chunk_size,
            overlap=dependencies.chunk_overlap,
        )
    except Exception:
        return {"error_summary": "chunking_failed:invalid_chunks"}
    if not chunks:
        return {"error_summary": "chunking_failed:no_chunks"}
    return {"chunks": chunks, "error_summary": None}


async def embed_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Embed every chunk and enforce the fixed batch contract."""

    texts = [chunk.text for chunk in state.get("chunks", [])]
    try:
        raw_vectors = await dependencies.embedding_provider.embed(texts)
        vectors = validate_embedding_batch(
            texts,
            raw_vectors,
            expected_dimension=dependencies.embedding_provider.dimension,
        )
    except EmbeddingBatchError as error:
        return {"error_summary": f"embedding_failed:{error}"}
    except Exception:
        return {"error_summary": "embedding_failed:provider_error"}
    return {"embeddings": vectors, "error_summary": None}


def _document_lock_id(document_id: UUID) -> int:
    return int.from_bytes(document_id.bytes[:8], byteorder="big", signed=True)


def _chunks_match(existing: list[DocumentChunk], drafts: list[ChunkDraft]) -> bool:
    return len(existing) == len(drafts) and all(
        chunk.ordinal == draft.ordinal
        and chunk.text == draft.text
        and chunk.content_hash == draft.content_hash
        and chunk.source_location == draft.source_location
        and chunk.chunk_metadata == draft.metadata
        for chunk, draft in zip(existing, drafts, strict=True)
    )


async def persist_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Advisory-lock and atomically replace all chunks for one document."""

    session = dependencies.session
    if session.in_transaction():
        await session.rollback()
    drafts = state.get("chunks", [])
    embeddings = state.get("embeddings", [])
    if len(drafts) != len(embeddings):
        return {"error_summary": "persistence_failed:chunk_replacement_failed"}
    try:
        async with session.begin():
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:lock_id)"),
                {"lock_id": _document_lock_id(state["document_id"])},
            )
            document = await session.scalar(
                select(Document)
                .where(Document.id == state["document_id"])
                .with_for_update()
            )
            if document is None:
                raise LookupError("document_not_found")
            existing = list(
                await session.scalars(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == document.id)
                    .order_by(DocumentChunk.ordinal)
                )
            )
            if not _chunks_match(existing, drafts):
                await session.execute(
                    delete(DocumentChunk).where(
                        DocumentChunk.document_id == document.id
                    )
                )
                session.add_all(
                    [
                        DocumentChunk(
                            document_id=document.id,
                            ordinal=draft.ordinal,
                            text=draft.text,
                            source_location=draft.source_location,
                            chunk_metadata=draft.metadata,
                            content_hash=draft.content_hash,
                            embedding=embedding,
                        )
                        for draft, embedding in zip(drafts, embeddings, strict=True)
                    ]
                )
                await session.flush()
            document.state = DocumentState.READY
            document.error_summary = None
        return {"status": DocumentState.READY, "error_summary": None}
    except Exception:
        await session.rollback()
        return {"error_summary": "persistence_failed:chunk_replacement_failed"}


async def mark_failed_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Persist a stable failure without mutating previously ready chunks."""

    if dependencies.session.in_transaction():
        await dependencies.session.rollback()
    document = await dependencies.session.get(Document, state["document_id"])
    if document is not None:
        document.state = DocumentState.FAILED
        document.error_summary = state.get("error_summary") or "ingestion_failed"
        await dependencies.session.commit()
    else:
        await dependencies.session.rollback()
    return {"status": DocumentState.FAILED}


def _route_after_processing(state: IngestionState) -> str:
    return "failed" if state.get("error_summary") else "parse"


def _route_success_or_failure(state: IngestionState) -> str:
    return "failed" if state.get("error_summary") else "success"


def build_ingestion_graph(dependencies: IngestionDependencies):  # type: ignore[no-untyped-def]
    """Compile the injectable ingestion subgraph."""

    async def processing(state: IngestionState) -> IngestionState:
        return await mark_processing_node(state, dependencies)

    async def parsing(state: IngestionState) -> IngestionState:
        return await parse_node(state, dependencies)

    async def chunking(state: IngestionState) -> IngestionState:
        return await chunk_node(state, dependencies)

    async def embedding(state: IngestionState) -> IngestionState:
        return await embed_node(state, dependencies)

    async def persisting(state: IngestionState) -> IngestionState:
        return await persist_node(state, dependencies)

    async def failing(state: IngestionState) -> IngestionState:
        return await mark_failed_node(state, dependencies)

    graph = StateGraph(IngestionState)
    graph.add_node("processing", processing)
    graph.add_node("parse", parsing)
    graph.add_node("chunk", chunking)
    graph.add_node("embed", embedding)
    graph.add_node("persist", persisting)
    graph.add_node("failed", failing)
    graph.add_edge(START, "processing")
    graph.add_conditional_edges(
        "processing",
        _route_after_processing,
        {"parse": "parse", "failed": "failed"},
    )
    graph.add_conditional_edges(
        "parse",
        _route_success_or_failure,
        {"success": "chunk", "failed": "failed"},
    )
    graph.add_conditional_edges(
        "chunk",
        _route_success_or_failure,
        {"success": "embed", "failed": "failed"},
    )
    graph.add_conditional_edges(
        "embed",
        _route_success_or_failure,
        {"success": "persist", "failed": "failed"},
    )
    graph.add_conditional_edges(
        "persist",
        _route_success_or_failure,
        {"success": END, "failed": "failed"},
    )
    graph.add_edge("failed", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile()
