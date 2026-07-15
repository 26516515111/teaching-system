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
