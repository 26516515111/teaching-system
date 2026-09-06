"""Ingestion state machine, retry, and durable replacement behavior."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes import FakeEmbeddingProvider

from teaching_learning.courses.models import Course
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.knowledge.parsers import DocumentParseError, TextBlock
from teaching_learning.providers.embeddings import EMBEDDING_DIMENSION
from teaching_learning.providers.storage import LocalObjectStorage
from teaching_learning.workflows.common.capabilities.ingestion_graph import (
    IngestionDependencies,
    build_ingestion_graph,
    persist_node,
)


def test_import_suppresses_only_upstream_serializer_default_warning() -> None:
    environment = os.environ.copy()
    source_root = str(Path(__file__).resolve().parents[3] / "src")
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        source_root
        if not existing_pythonpath
        else os.pathsep.join((source_root, existing_pythonpath))
    )
    result = subprocess.run(
        [
            sys.executable,
            "-W",
            "always",
            "-c",
            "import teaching_learning.workflows.common.capabilities.ingestion_graph",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert "default value of `allowed_objects`" not in result.stderr


class SequencedParser:
    def __init__(self, outcomes: Sequence[list[TextBlock] | Exception]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(
        self,
        data: bytes,
        mime_type: str,
        *,
        max_extracted_characters: int,
        max_pages: int,
        max_blocks: int,
        max_pdf_encoded_stream_bytes: int,
        max_pdf_decoded_stream_bytes: int,
        max_pdf_stream_ratio: int,
        max_pdf_graph_depth: int,
        max_pdf_graph_objects: int,
    ) -> list[TextBlock]:
        del (
            data,
            mime_type,
            max_extracted_characters,
            max_pages,
            max_blocks,
            max_pdf_encoded_stream_bytes,
            max_pdf_decoded_stream_bytes,
            max_pdf_stream_ratio,
            max_pdf_graph_depth,
            max_pdf_graph_objects,
        )
        outcome = self.outcomes[min(self.calls, len(self.outcomes) - 1)]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class InconsistentEmbeddingProvider(FakeEmbeddingProvider):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = await super().embed(texts)
        if len(vectors) > 1:
            vectors[-1] = vectors[-1][:-1]
        return vectors


async def _seed_document(
    session: AsyncSession,
    storage: LocalObjectStorage,
    *,
    data: bytes = b"alpha beta gamma delta epsilon",
) -> Document:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"u_{uuid4().hex[:12]}",
        password_digest="digest",
        role=UserRole.TEACHER,
        display_name="Teacher",
        subject="Math",
        teaching_grade="Grade 10",
        teaching_style="guided",
    )
    session.add(user)
    await session.flush()
    course = Course(
        teacher_id=user.id,
        name="Algebra",
        subject="Math",
        grade="Grade 10",
        invite_digest=uuid4().hex + uuid4().hex,
        invite_rotated_at=datetime.now(UTC),
    )
    session.add(course)
    await session.flush()
    storage_key = storage.put_bytes("notes.txt", data)
    document = Document(
        course_id=course.id,
        uploader_id=user.id,
        original_filename="notes.txt",
        mime_type="text/plain",
        content_hash=hashlib.sha256(data).hexdigest(),
        storage_key=storage_key,
        state=DocumentState.PENDING,
    )
    session.add(document)
    await session.commit()
    return document


@pytest.mark.asyncio
async def test_parse_retries_twice_then_ingestion_becomes_ready(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parsed = [TextBlock("alpha beta gamma", {"line": 1}, {"kind": "line"})]
    parser = SequencedParser(
        [
            DocumentParseError("document_parse_failed"),
            DocumentParseError("document_parse_failed"),
            parsed,
        ]
    )
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
        chunk_size=12,
        chunk_overlap=3,
    )

    result = await build_ingestion_graph(dependencies).ainvoke(
        {"document_id": document.id}
    )

    await db_session.refresh(document)
    chunks = list(
        await db_session.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id == document.id)
        )
    )
    assert parser.calls == 3
    assert result["status"] == DocumentState.READY
    assert result["parse_attempts"] == 3
    assert document.state == DocumentState.READY
    assert chunks


@pytest.mark.asyncio
async def test_parse_exhaustion_marks_document_failed_with_stable_error(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser([DocumentParseError("document_parse_failed")])
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
    )

    result = await build_ingestion_graph(dependencies).ainvoke(
        {"document_id": document.id}
    )

    await db_session.refresh(document)
    assert parser.calls == 3
    assert result["status"] == DocumentState.FAILED
    assert result["error_summary"] == "parse_failed:document_parse_failed"
    assert document.state == DocumentState.FAILED
    assert document.error_summary == "parse_failed:document_parse_failed"


def test_parse_attempt_limit_cannot_exceed_three(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="^invalid_parse_attempt_limit$"):
        IngestionDependencies(
            session=None,  # type: ignore[arg-type]
            storage=LocalObjectStorage(tmp_path),
            parser=SequencedParser([[TextBlock("content", {"line": 1}, {})]]),
            embedding_provider=FakeEmbeddingProvider(),
            max_parse_attempts=4,
        )


@pytest.mark.asyncio
async def test_parser_budget_failure_is_stable_and_not_retried(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser([DocumentParseError("document_character_limit_exceeded")])
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
    )

    result = await build_ingestion_graph(dependencies).ainvoke(
        {"document_id": document.id}
    )

    assert parser.calls == 1
    assert result["status"] == DocumentState.FAILED
    assert result["error_summary"] == ("parse_failed:document_character_limit_exceeded")


@pytest.mark.asyncio
async def test_unsupported_pdf_filter_is_permanent_and_not_retried(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser(
        [DocumentParseError("document_pdf_content_filter_unsupported")]
    )
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
    )

    result = await build_ingestion_graph(dependencies).ainvoke(
        {"document_id": document.id}
    )

    assert parser.calls == 1
    assert result["status"] == DocumentState.FAILED
    assert result["error_summary"] == (
        "parse_failed:document_pdf_content_filter_unsupported"
    )


@pytest.mark.asyncio
async def test_reingestion_of_same_content_is_idempotent(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser(
        [[TextBlock("repeatable course content", {"line": 1}, {})]]
    )
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
        chunk_size=10,
        chunk_overlap=2,
    )
    graph = build_ingestion_graph(dependencies)

    await graph.ainvoke({"document_id": document.id})
    first_chunks = list(
        await db_session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.ordinal)
        )
    )
    first_ids = [chunk.id for chunk in first_chunks]
    await graph.ainvoke({"document_id": document.id})
    second_chunks = list(
        await db_session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.ordinal)
        )
    )

    assert [chunk.id for chunk in second_chunks] == first_ids
    assert [chunk.content_hash for chunk in second_chunks] == [
        chunk.content_hash for chunk in first_chunks
    ]


@pytest.mark.asyncio
async def test_embedding_shape_failure_preserves_previous_ready_chunks(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    good_dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=SequencedParser(
            [[TextBlock("old one old two old three", {"line": 1}, {})]]
        ),
        embedding_provider=FakeEmbeddingProvider(),
        chunk_size=10,
        chunk_overlap=2,
    )
    await build_ingestion_graph(good_dependencies).ainvoke({"document_id": document.id})
    original = list(
        await db_session.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id == document.id)
        )
    )
    original_ids = {chunk.id for chunk in original}
    bad_dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=SequencedParser(
            [[TextBlock("new one new two new three", {"line": 9}, {})]]
        ),
        embedding_provider=InconsistentEmbeddingProvider(),
        chunk_size=10,
        chunk_overlap=2,
        parser_version="structured-v2",
    )

    result = await build_ingestion_graph(bad_dependencies).ainvoke(
        {"document_id": document.id}
    )
    await db_session.refresh(document)
    remaining_ids = set(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document.id)
        )
    )

    assert result["status"] == DocumentState.FAILED
    assert result["error_summary"] == "embedding_failed:inconsistent_batch_dimension"
    assert document.state == DocumentState.FAILED
    assert document.error_summary == "embedding_failed:inconsistent_batch_dimension"
    assert remaining_ids == original_ids


@pytest.mark.asyncio
async def test_successful_reingestion_atomically_replaces_stale_chunks(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser(
        [
            [TextBlock("old one old two old three", {"line": 1}, {})],
            [TextBlock("new one new two new three", {"line": 9}, {})],
        ]
    )
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
        chunk_size=10,
        chunk_overlap=2,
    )
    await build_ingestion_graph(dependencies).ainvoke({"document_id": document.id})
    old_ids = set(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document.id)
        )
    )
    replacement_dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=FakeEmbeddingProvider(),
        chunk_size=10,
        chunk_overlap=2,
        parser_version="structured-v2",
    )
    await build_ingestion_graph(replacement_dependencies).ainvoke(
        {"document_id": document.id}
    )
    replacements = list(
        await db_session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.ordinal)
        )
    )

    assert old_ids.isdisjoint(chunk.id for chunk in replacements)
    assert (
        "".join(chunk.text for chunk in replacements).replace(" ", "").count("new") >= 1
    )
    assert all(chunk.source_location["start"] == {"line": 9} for chunk in replacements)


@pytest.mark.asyncio
async def test_persist_failure_rolls_back_stale_chunk_deletion(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    good_dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=SequencedParser([[TextBlock("old content", {"line": 1}, {})]]),
        embedding_provider=FakeEmbeddingProvider(),
    )
    await build_ingestion_graph(good_dependencies).ainvoke({"document_id": document.id})
    document_id = document.id
    original_ids = set(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document_id)
        )
    )
    state = {
        "document_id": document_id,
        "chunks": [
            good_dependencies.chunker(
                [TextBlock("replacement", {"line": 2}, {})],
                chunk_size=100,
                overlap=0,
            )[0]
        ],
        "embeddings": [[0.0] * (EMBEDDING_DIMENSION - 1)],
    }

    result = await persist_node(state, good_dependencies)
    remaining_ids = set(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document_id)
        )
    )

    assert result["error_summary"] == "persistence_failed:chunk_replacement_failed"
    assert remaining_ids == original_ids


@pytest.mark.asyncio
async def test_embedding_provider_is_called_in_bounded_batches(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    provider = FakeEmbeddingProvider(model_key="fake-v1")
    dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=SequencedParser(
            [[TextBlock("one two three four five six", {"line": 1}, {})]]
        ),
        embedding_provider=provider,
        chunk_size=5,
        chunk_overlap=0,
        max_embedding_batch_size=2,
    )

    result = await build_ingestion_graph(dependencies).ainvoke(
        {"document_id": document.id}
    )

    assert result["status"] == DocumentState.READY
    assert provider.calls
    assert all(len(batch) <= 2 for batch in provider.calls)


@pytest.mark.asyncio
async def test_same_pipeline_fingerprint_skips_provider_and_preserves_chunk_ids(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser([[TextBlock("stable embedded content", {"line": 1}, {})]])
    first_provider = FakeEmbeddingProvider(model_key="fake-v1")
    first_dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=first_provider,
    )
    await build_ingestion_graph(first_dependencies).ainvoke(
        {"document_id": document.id}
    )
    first_ids = list(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document.id)
        )
    )
    duplicate_provider = FakeEmbeddingProvider(model_key="fake-v1")
    duplicate_dependencies = IngestionDependencies(
        session=db_session,
        storage=storage,
        parser=parser,
        embedding_provider=duplicate_provider,
    )

    result = await build_ingestion_graph(duplicate_dependencies).ainvoke(
        {"document_id": document.id}
    )
    second_ids = list(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document.id)
        )
    )

    assert result["status"] == DocumentState.READY
    assert duplicate_provider.calls == []
    assert second_ids == first_ids


@pytest.mark.asyncio
async def test_new_embedding_model_key_replaces_identical_text_embeddings(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document = await _seed_document(db_session, storage)
    parser = SequencedParser([[TextBlock("stable embedded content", {"line": 1}, {})]])
    await build_ingestion_graph(
        IngestionDependencies(
            session=db_session,
            storage=storage,
            parser=parser,
            embedding_provider=FakeEmbeddingProvider(model_key="fake-v1"),
        )
    ).ainvoke({"document_id": document.id})
    first_ids = set(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document.id)
        )
    )
    first_embeddings = list(
        await db_session.scalars(
            select(DocumentChunk.embedding).where(
                DocumentChunk.document_id == document.id
            )
        )
    )
    new_provider = FakeEmbeddingProvider(model_key="fake-v2")

    await build_ingestion_graph(
        IngestionDependencies(
            session=db_session,
            storage=storage,
            parser=parser,
            embedding_provider=new_provider,
        )
    ).ainvoke({"document_id": document.id})
    second_ids = set(
        await db_session.scalars(
            select(DocumentChunk.id).where(DocumentChunk.document_id == document.id)
        )
    )
    second_embeddings = list(
        await db_session.scalars(
            select(DocumentChunk.embedding).where(
                DocumentChunk.document_id == document.id
            )
        )
    )

    assert new_provider.calls
    assert second_ids.isdisjoint(first_ids)
    assert second_embeddings != first_embeddings
