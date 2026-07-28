"""Durable task progress history and SSE cursor contracts."""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import User, UserRole
from teaching_learning.tasks.events import append_progress, iter_progress_events
from teaching_learning.tasks.service import create_task


@pytest_asyncio.fixture(autouse=True)
async def clean_sse_tables() -> AsyncIterator[None]:
    async with get_engine().begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE task_progress_events, task_deliveries, "
                "task_dispatch_outbox, resume_outbox_events, audit_events, approvals, "
                "artifacts, exercises, content_versions, tasks, course_memberships, "
                "courses, refresh_tokens, users CASCADE"
            )
        )
    yield


async def _task() -> object:
    async with get_sessionmaker()() as session:
        owner = User(
            email=f"{uuid4()}@example.test",
            username=f"u_{uuid4().hex[:12]}",
            password_digest="x",
            role=UserRole.TEACHER,
            display_name="Teacher",
            subject="Physics",
            teaching_grade="10",
            teaching_style="guided",
        )
        session.add(owner)
        await session.flush()
        task = await create_task(
            session,
            owner,
            course_id=None,
            task_type="teacher_prep",
            input_snapshot={"topic": "Forces", "source_sections": []},
            bypass_course_check=True,
        )
        return task


async def test_last_event_id_three_starts_with_four_without_duplicates() -> None:
    task = await _task()
    async with get_sessionmaker()() as session:
        for number in range(2, 6):
            event = await append_progress(
                session, task_id=task.id, kind="step", data={"number": number}
            )
            assert event.event_id == number

    events = [
        event
        async for event in iter_progress_events(task.id, after_event_id=3, listen=False)
    ]
    assert [event.event_id for event in events] == [4, 5]


async def test_redis_unavailable_does_not_lose_postgres_history() -> None:
    task = await _task()
    stream = iter_progress_events(
        task.id,
        after_event_id=0,
        listen=True,
        redis_url="redis://127.0.0.1:1/0",
        keepalive_seconds=0.01,
    )
    try:
        event = await anext(stream)
    finally:
        await stream.aclose()
    assert event is not None
    assert event.kind == "queued"


async def test_reconnect_reads_history_added_after_previous_cursor() -> None:
    task = await _task()
    async with get_sessionmaker()() as session:
        for number in range(2, 4):
            await append_progress(
                session, task_id=task.id, kind="step", data={"number": number}
            )
    first = [
        event
        async for event in iter_progress_events(task.id, after_event_id=0, listen=False)
    ]
    async with get_sessionmaker()() as session:
        await append_progress(
            session, task_id=task.id, kind="complete", data={"number": 4}
        )
    second = [
        event
        async for event in iter_progress_events(
            task.id, after_event_id=first[-1].event_id, listen=False
        )
    ]
    assert [event.event_id for event in first + second] == [1, 2, 3, 4]
