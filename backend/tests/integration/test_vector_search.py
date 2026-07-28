"""PostgreSQL pgvector persistence and distance ordering."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.courses.models import Course
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.knowledge.retrieval import (
    enrich_task_input_with_retrieval,
    retrieve_course_sections,
)
from teaching_learning.providers.embeddings import EMBEDDING_DIMENSION


def _vector(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (EMBEDDING_DIMENSION - 2)


@pytest.mark.asyncio
async def test_vector_distance_orders_nearest_chunks_and_round_trips_source_metadata(
    db_session: AsyncSession,
) -> None:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"u_{uuid4().hex[:12]}",
        password_digest="digest",
        role=UserRole.TEACHER,
        display_name="Teacher",
        subject="Math",
        teaching_grade="10",
        teaching_style="guided",
    )
    db_session.add(user)
    await db_session.flush()
    course = Course(
        teacher_id=user.id,
        name="Vectors",
        subject="Math",
        grade="10",
        invite_digest=uuid4().hex + uuid4().hex,
        invite_rotated_at=datetime.now(UTC),
    )
    db_session.add(course)
    await db_session.flush()
    document = Document(
        course_id=course.id,
        uploader_id=user.id,
        original_filename="vectors.txt",
        mime_type="text/plain",
        content_hash="a" * 64,
        storage_key="objects/aa/" + "a" * 64 + ".txt",
        state=DocumentState.READY,
    )
    db_session.add(document)
    await db_session.flush()
    db_session.add_all(
        [
            DocumentChunk(
                document_id=document.id,
                ordinal=0,
                text="closest",
                source_location={"start": {"line": 1}, "end": {"line": 1}},
                chunk_metadata={"kind": "line"},
                content_hash="1" * 64,
                embedding=_vector(1.0, 0.0),
            ),
            DocumentChunk(
                document_id=document.id,
                ordinal=1,
                text="middle",
                source_location={"start": {"line": 2}, "end": {"line": 2}},
                chunk_metadata={"kind": "line"},
                content_hash="2" * 64,
                embedding=_vector(0.5, 0.5),
            ),
            DocumentChunk(
                document_id=document.id,
                ordinal=2,
                text="farthest",
                source_location={"start": {"line": 3}, "end": {"line": 3}},
                chunk_metadata={"kind": "line"},
                content_hash="3" * 64,
                embedding=_vector(-1.0, 0.0),
            ),
        ]
    )
    await db_session.commit()

    chunks = list(
        await db_session.scalars(
            select(DocumentChunk).order_by(
                DocumentChunk.embedding.cosine_distance(_vector(1.0, 0.0))
            )
        )
    )

    assert [chunk.text for chunk in chunks] == ["closest", "middle", "farthest"]
    assert chunks[0].source_location == {
        "start": {"line": 1},
        "end": {"line": 1},
    }
    assert chunks[0].chunk_metadata == {"kind": "line"}


class StaticEmbeddingProvider:
    dimension = EMBEDDING_DIMENSION
    model_key = "static-test"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [_vector(1.0, 0.0) for _ in texts]


async def _course_with_document(
    db_session: AsyncSession,
    *,
    user: User,
    name: str,
    state: DocumentState,
) -> tuple[Course, Document]:
    course = Course(
        teacher_id=user.id,
        name=name,
        subject="Math",
        grade="10",
        invite_digest=uuid4().hex + uuid4().hex,
        invite_rotated_at=datetime.now(UTC),
    )
    db_session.add(course)
    await db_session.flush()
    document = Document(
        course_id=course.id,
        uploader_id=user.id,
        original_filename=f"{name}.txt",
        mime_type="text/plain",
        content_hash=uuid4().hex + uuid4().hex,
        storage_key=f"objects/{uuid4().hex}.txt",
        state=state,
    )
    db_session.add(document)
    await db_session.flush()
    return course, document


def _chunk(
    document: Document,
    *,
    ordinal: int,
    body: str,
    vector: list[float],
) -> DocumentChunk:
    return DocumentChunk(
        document_id=document.id,
        ordinal=ordinal,
        text=body,
        source_location={"page": ordinal + 1},
        chunk_metadata={"kind": "page"},
        content_hash=uuid4().hex + uuid4().hex,
        embedding=vector,
    )


@pytest.mark.asyncio
async def test_retrieval_is_course_scoped_ready_ordered_and_bounded(
    db_session: AsyncSession,
) -> None:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"u_{uuid4().hex[:12]}",
        password_digest="digest",
        role=UserRole.TEACHER,
        display_name="Teacher",
        subject="Math",
        teaching_grade="10",
        teaching_style="guided",
    )
    db_session.add(user)
    await db_session.flush()
    course, ready = await _course_with_document(
        db_session, user=user, name="target", state=DocumentState.READY
    )
    _, pending = await _course_with_document(
        db_session, user=user, name="pending", state=DocumentState.PENDING
    )
    _, other = await _course_with_document(
        db_session, user=user, name="other", state=DocumentState.READY
    )
    db_session.add_all(
        [
            _chunk(
                ready,
                ordinal=0,
                body="closest chunk",
                vector=_vector(1.0, 0.0),
            ),
            _chunk(
                ready,
                ordinal=1,
                body="middle chunk",
                vector=_vector(0.5, 0.5),
            ),
            _chunk(
                ready,
                ordinal=2,
                body="not selected",
                vector=_vector(-1.0, 0.0),
            ),
            _chunk(
                pending,
                ordinal=0,
                body="pending closest",
                vector=_vector(1.0, 0.0),
            ),
            _chunk(
                other,
                ordinal=0,
                body="other course closest",
                vector=_vector(1.0, 0.0),
            ),
        ]
    )
    await db_session.flush()
    provider = StaticEmbeddingProvider()

    sections = await retrieve_course_sections(
        session=db_session,
        course_id=course.id,
        query="vector lesson",
        embedding_provider=provider,
        top_k=2,
        max_chunk_chars=9,
        max_total_chars=14,
    )

    assert provider.calls == [["vector lesson"]]
    assert [section["body"] for section in sections] == ["closest c", "middl"]
    assert all(section["heading"].startswith("target.txt") for section in sections)
    assert "page" in sections[0]["heading"]


@pytest.mark.asyncio
async def test_enrichment_preserves_supplied_sections_and_uses_learning_goal(
    db_session: AsyncSession,
) -> None:
    provider = StaticEmbeddingProvider()
    course_id = uuid4()
    original = {
        "topic": "fallback topic",
        "learning_goal": "primary learning goal",
        "source_sections": [{"heading": "User note", "body": "Keep me"}],
    }

    enriched = await enrich_task_input_with_retrieval(
        session=db_session,
        course_id=course_id,
        task_input=original,
        embedding_provider=provider,
    )

    assert provider.calls == [["primary learning goal"]]
    assert enriched["source_sections"] == original["source_sections"]
    assert enriched is not original
