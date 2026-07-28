"""Independent-session ingestion race and idempotency tests."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select

from teaching_learning.courses.models import Course
from teaching_learning.db import get_sessionmaker
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.knowledge.parsers import TextBlock
from teaching_learning.providers.storage import LocalObjectStorage
from teaching_learning.workflows.common.capabilities.ingestion_graph import (
    IngestionDependencies,
    build_ingestion_graph,
)
from tests.fakes import FakeEmbeddingProvider


class StaticParser:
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
        return [TextBlock("race safe content", {"line": 1}, {"kind": "line"})]


class BlockingEmbeddingProvider(FakeEmbeddingProvider):
    def __init__(self, *, fail_after_release: bool) -> None:
        super().__init__(model_key="race-model-v1")
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.fail_after_release = fail_after_release

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.started.set()
        await self.release.wait()
        if self.fail_after_release:
            self.calls.append(list(texts))
            raise RuntimeError("delayed provider failure")
        return await super().embed(texts)


async def _seed_document(storage: LocalObjectStorage) -> tuple[UUID, UUID, UUID]:
    data = b"race safe content"
    async with get_sessionmaker()() as session:
        user = User(
            email=f"{uuid4().hex}@example.test",
            username=f"race_{uuid4().hex[:12]}",
            password_digest="digest",
            role=UserRole.TEACHER,
            display_name="Race Teacher",
            subject="Math",
            teaching_grade="10",
            teaching_style="guided",
        )
        session.add(user)
        await session.flush()
        course = Course(
            teacher_id=user.id,
            name="Race Course",
            subject="Math",
            grade="10",
            invite_digest=uuid4().hex + uuid4().hex,
            invite_rotated_at=datetime.now(UTC),
        )
        session.add(course)
        await session.flush()
        document = Document(
            course_id=course.id,
            uploader_id=user.id,
            original_filename="race.txt",
            mime_type="text/plain",
            content_hash=hashlib.sha256(data).hexdigest(),
            storage_key=storage.put_bytes("race.txt", data),
            state=DocumentState.PENDING,
        )
        session.add(document)
        await session.commit()
        return document.id, course.id, user.id


async def _cleanup(document_id: UUID, course_id: UUID, user_id: UUID) -> None:
    async with get_sessionmaker()() as session:
        await session.execute(delete(Document).where(Document.id == document_id))
        await session.execute(delete(Course).where(Course.id == course_id))
        await session.execute(delete(User).where(User.id == user_id))
        await session.commit()


def _dependencies(session, storage, provider):  # type: ignore[no-untyped-def]
    return IngestionDependencies(
        session=session,
        storage=storage,
        parser=StaticParser(),
        embedding_provider=provider,
        chunk_size=8,
        chunk_overlap=2,
    )


@pytest.mark.asyncio
async def test_older_failure_cannot_overwrite_newer_ready(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    document_id, course_id, user_id = await _seed_document(storage)
    older_provider = BlockingEmbeddingProvider(fail_after_release=True)
    try:
        async with (
            get_sessionmaker()() as older_session,
            get_sessionmaker()() as newer_session,
        ):
            older_task = asyncio.create_task(
                build_ingestion_graph(
                    _dependencies(older_session, storage, older_provider)
                ).ainvoke({"document_id": document_id})
            )
            await asyncio.wait_for(older_provider.started.wait(), timeout=5)
            newer_result = await build_ingestion_graph(
                _dependencies(
                    newer_session,
                    storage,
                    FakeEmbeddingProvider(model_key="race-model-v1"),
                )
            ).ainvoke({"document_id": document_id})
            older_provider.release.set()
            older_result = await asyncio.wait_for(older_task, timeout=5)

        async with get_sessionmaker()() as inspection:
            document = await inspection.get(Document, document_id)
            chunk_count = await inspection.scalar(
                select(func.count(DocumentChunk.id)).where(
                    DocumentChunk.document_id == document_id
                )
            )
        assert newer_result["status"] == DocumentState.READY
        assert older_result["status"] == DocumentState.READY
        assert older_result["error_summary"] is None
        assert document is not None
        assert document.state == DocumentState.READY
        assert document.error_summary is None
        assert chunk_count and chunk_count > 0
    finally:
        older_provider.release.set()
        await _cleanup(document_id, course_id, user_id)


@pytest.mark.asyncio
async def test_ready_duplicate_is_noop_across_independent_sessions(
    tmp_path: Path,
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document_id, course_id, user_id = await _seed_document(storage)
    try:
        async with get_sessionmaker()() as first_session:
            await build_ingestion_graph(
                _dependencies(
                    first_session,
                    storage,
                    FakeEmbeddingProvider(model_key="race-model-v1"),
                )
            ).ainvoke({"document_id": document_id})
        async with get_sessionmaker()() as inspection:
            first_ids = list(
                await inspection.scalars(
                    select(DocumentChunk.id).where(
                        DocumentChunk.document_id == document_id
                    )
                )
            )
        duplicate_provider = FakeEmbeddingProvider(model_key="race-model-v1")
        async with get_sessionmaker()() as duplicate_session:
            result = await build_ingestion_graph(
                _dependencies(duplicate_session, storage, duplicate_provider)
            ).ainvoke({"document_id": document_id})
        async with get_sessionmaker()() as inspection:
            document = await inspection.get(Document, document_id)
            second_ids = list(
                await inspection.scalars(
                    select(DocumentChunk.id).where(
                        DocumentChunk.document_id == document_id
                    )
                )
            )
        assert result["status"] == DocumentState.READY
        assert duplicate_provider.calls == []
        assert second_ids == first_ids
        assert document is not None
        assert document.state == DocumentState.READY
        assert document.active_ingestion_id is None
    finally:
        await _cleanup(document_id, course_id, user_id)


@pytest.mark.asyncio
async def test_concurrent_duplicate_has_one_chunk_set(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    document_id, course_id, user_id = await _seed_document(storage)
    older_provider = BlockingEmbeddingProvider(fail_after_release=False)
    try:
        async with (
            get_sessionmaker()() as older_session,
            get_sessionmaker()() as newer_session,
        ):
            older_task = asyncio.create_task(
                build_ingestion_graph(
                    _dependencies(older_session, storage, older_provider)
                ).ainvoke({"document_id": document_id})
            )
            await asyncio.wait_for(older_provider.started.wait(), timeout=5)
            newer_result = await build_ingestion_graph(
                _dependencies(
                    newer_session,
                    storage,
                    FakeEmbeddingProvider(model_key="race-model-v1"),
                )
            ).ainvoke({"document_id": document_id})
            older_provider.release.set()
            older_result = await asyncio.wait_for(older_task, timeout=5)
        async with get_sessionmaker()() as inspection:
            chunks = list(
                await inspection.scalars(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == document_id)
                    .order_by(DocumentChunk.ordinal)
                )
            )
        assert newer_result["status"] == DocumentState.READY
        assert older_result["status"] == DocumentState.READY
        assert chunks
        assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
        assert len({chunk.ordinal for chunk in chunks}) == len(chunks)
    finally:
        older_provider.release.set()
        await _cleanup(document_id, course_id, user_id)
