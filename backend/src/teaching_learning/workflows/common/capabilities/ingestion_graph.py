"""Retrying LangGraph subgraph for durable document ingestion."""

from __future__ import annotations

import hashlib
import json
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict
from uuid import UUID, uuid4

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
    is_permanent_parse_error,
    parse_document,
)
from teaching_learning.knowledge.pdf_preflight import (
    PDF_MAX_CONTENT_STREAM_RATIO,
    PDF_MAX_DECODED_CONTENT_BYTES,
    PDF_MAX_ENCODED_CONTENT_BYTES,
    PDF_MAX_TEXT_GRAPH_DEPTH,
    PDF_MAX_TEXT_GRAPH_OBJECTS,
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
    ingestion_id: UUID
    fingerprint: str
    terminal: bool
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
    chunk_size: int = 2400
    chunk_overlap: int = 300
    max_parse_attempts: int = 3
    max_extracted_characters: int = 8_000_000
    max_pages: int = 2_000
    max_blocks: int = 20_000
    max_chunks: int = 10_000
    max_embedding_batch_size: int = 64
    max_pdf_encoded_stream_bytes: int = PDF_MAX_ENCODED_CONTENT_BYTES
    max_pdf_decoded_stream_bytes: int = PDF_MAX_DECODED_CONTENT_BYTES
    max_pdf_stream_ratio: int = PDF_MAX_CONTENT_STREAM_RATIO
    max_pdf_graph_depth: int = PDF_MAX_TEXT_GRAPH_DEPTH
    max_pdf_graph_objects: int = PDF_MAX_TEXT_GRAPH_OBJECTS
    parser_version: str = "structured-v1"
    chunker_version: str = "semantic-boundary-v2"

    def __post_init__(self) -> None:
        if not 1 <= self.max_parse_attempts <= 3:
            raise ValueError("invalid_parse_attempt_limit")
        if (
            min(
                self.max_extracted_characters,
                self.max_pages,
                self.max_blocks,
                self.max_chunks,
                self.max_embedding_batch_size,
                self.max_pdf_encoded_stream_bytes,
                self.max_pdf_decoded_stream_bytes,
                self.max_pdf_stream_ratio,
                self.max_pdf_graph_depth,
                self.max_pdf_graph_objects,
            )
            <= 0
        ):
            raise ValueError("invalid_ingestion_budget")
        if not self.embedding_provider.model_key:
            raise ValueError("invalid_embedding_model_key")
        if self.embedding_provider.dimension <= 0:
            raise ValueError("invalid_embedding_dimension")


def _pipeline_fingerprint(
    document: Document, dependencies: IngestionDependencies
) -> str:
    payload = {
        "content_hash": document.content_hash,
        "parser_version": dependencies.parser_version,
        "chunker_version": dependencies.chunker_version,
        "chunk_size": dependencies.chunk_size,
        "chunk_overlap": dependencies.chunk_overlap,
        "max_extracted_characters": dependencies.max_extracted_characters,
        "max_pages": dependencies.max_pages,
        "max_blocks": dependencies.max_blocks,
        "max_chunks": dependencies.max_chunks,
        "embedding_model_key": dependencies.embedding_provider.model_key,
        "embedding_dimension": dependencies.embedding_provider.dimension,
        "max_embedding_batch_size": dependencies.max_embedding_batch_size,
        "max_pdf_encoded_stream_bytes": dependencies.max_pdf_encoded_stream_bytes,
        "max_pdf_decoded_stream_bytes": dependencies.max_pdf_decoded_stream_bytes,
        "max_pdf_stream_ratio": dependencies.max_pdf_stream_ratio,
        "max_pdf_graph_depth": dependencies.max_pdf_graph_depth,
        "max_pdf_graph_objects": dependencies.max_pdf_graph_objects,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


async def _lock_document(session: AsyncSession, document_id: UUID) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"),
        {"lock_id": _document_lock_id(document_id)},
    )


async def mark_processing_node(
    state: IngestionState, dependencies: IngestionDependencies
) -> IngestionState:
    """Durably transition a known document to processing."""

    session = dependencies.session
    if session.in_transaction():
        await session.rollback()
    ingestion_id = state.get("ingestion_id", uuid4())
    async with session.begin():
        await _lock_document(session, state["document_id"])
        document = await session.scalar(
            select(Document)
            .where(Document.id == state["document_id"])
            .with_for_update()
        )
        if document is None:
            return {
                "ingestion_id": ingestion_id,
                "status": DocumentState.FAILED,
                "terminal": True,
                "error_summary": "document_not_found",
            }
        fingerprint = _pipeline_fingerprint(document, dependencies)
        has_chunks = (
            await session.scalar(
                select(DocumentChunk.id)
                .where(DocumentChunk.document_id == document.id)
                .limit(1)
            )
            is not None
        )
        if (
            document.state == DocumentState.READY
            and document.ingestion_fingerprint == fingerprint
            and has_chunks
        ):
            return {
                "ingestion_id": ingestion_id,
                "fingerprint": fingerprint,
                "status": DocumentState.READY,
                "terminal": True,
                "error_summary": None,
            }
        document.active_ingestion_id = ingestion_id
        document.state = DocumentState.PROCESSING
        document.error_summary = None
    return {
        "ingestion_id": ingestion_id,
        "fingerprint": fingerprint,
        "status": DocumentState.PROCESSING,
        "terminal": False,
        "error_summary": None,
    }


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
            blocks = dependencies.parser(
                data,
                mime_type,
                max_extracted_characters=dependencies.max_extracted_characters,
                max_pages=dependencies.max_pages,
                max_blocks=dependencies.max_blocks,
                max_pdf_encoded_stream_bytes=(
                    dependencies.max_pdf_encoded_stream_bytes
                ),
                max_pdf_decoded_stream_bytes=(
                    dependencies.max_pdf_decoded_stream_bytes
                ),
                max_pdf_stream_ratio=dependencies.max_pdf_stream_ratio,
                max_pdf_graph_depth=dependencies.max_pdf_graph_depth,
                max_pdf_graph_objects=dependencies.max_pdf_graph_objects,
            )
            if not blocks:
                raise DocumentParseError("document_has_no_extractable_text")
            return {
                "parse_attempts": attempt,
                "blocks": blocks,
                "error_summary": None,
            }
        except DocumentParseError as error:
            last_error = str(error) or "document_parse_failed"
            if is_permanent_parse_error(last_error):
                return {
                    "parse_attempts": attempt,
                    "error_summary": f"parse_failed:{last_error}",
                }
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
            max_chunks=dependencies.max_chunks,
        )
    except Exception as error:
        if str(error) == "chunk_limit_exceeded":
            return {"error_summary": "chunking_failed:chunk_limit_exceeded"}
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
        vectors: list[list[float]] = []
        batch_size = dependencies.max_embedding_batch_size
        for start in range(0, len(texts), batch_size):
            batch_texts = texts[start : start + batch_size]
            raw_batch = await dependencies.embedding_provider.embed(batch_texts)
            vectors.extend(
                validate_embedding_batch(
                    batch_texts,
                    raw_batch,
                    expected_dimension=dependencies.embedding_provider.dimension,
                )
            )
        vectors = validate_embedding_batch(
            texts, vectors, expected_dimension=dependencies.embedding_provider.dimension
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
    if (
        len(drafts) != len(embeddings)
        or state.get("ingestion_id") is None
        or state.get("fingerprint") is None
    ):
        return {"error_summary": "persistence_failed:chunk_replacement_failed"}
    try:
        async with session.begin():
            await _lock_document(session, state["document_id"])
            document = await session.scalar(
                select(Document)
                .where(Document.id == state["document_id"])
                .with_for_update()
            )
            if document is None:
                raise LookupError("document_not_found")
            if document.active_ingestion_id != state.get("ingestion_id"):
                return {
                    "status": document.state,
                    "terminal": True,
                    "error_summary": None,
                }
            existing = list(
                await session.scalars(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == document.id)
                    .order_by(DocumentChunk.ordinal)
                )
            )
            if document.ingestion_fingerprint != state.get(
                "fingerprint"
            ) or not _chunks_match(existing, drafts):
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
            document.ingestion_fingerprint = state["fingerprint"]
            document.active_ingestion_id = None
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
    session = dependencies.session
    async with session.begin():
        await _lock_document(session, state["document_id"])
        document = await session.scalar(
            select(Document)
            .where(Document.id == state["document_id"])
            .with_for_update()
        )
        if document is None:
            return {"status": DocumentState.FAILED, "terminal": True}
        if state.get(
            "ingestion_id"
        ) is None or document.active_ingestion_id != state.get("ingestion_id"):
            return {
                "status": document.state,
                "terminal": True,
                "error_summary": document.error_summary,
            }
        document.state = DocumentState.FAILED
        document.error_summary = state.get("error_summary") or "ingestion_failed"
        document.active_ingestion_id = None
    return {"status": DocumentState.FAILED, "terminal": True}


def _route_after_processing(state: IngestionState) -> str:
    if state.get("terminal"):
        return "done"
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

    # 文档入库是带统一失败出口的线性流水线；每个节点只向可 checkpoint
    # 的状态写入自己负责的阶段结果。
    graph = StateGraph(IngestionState)
    graph.add_node("processing", processing)
    graph.add_node("parse", parsing)
    graph.add_node("chunk", chunking)
    graph.add_node("embed", embedding)
    graph.add_node("persist", persisting)
    graph.add_node("failed", failing)
    graph.add_edge(START, "processing")
    # READY 文档如果 fingerprint 相同，则直接幂等结束；否则继续执行
    # parse、chunk、embed、persist 四个处理阶段。
    graph.add_conditional_edges(
        "processing",
        _route_after_processing,
        {"parse": "parse", "failed": "failed", "done": END},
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
