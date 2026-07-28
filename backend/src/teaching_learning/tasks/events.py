"""Resume envelopes and PostgreSQL-first progress event streaming."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import Approval, ResumeOutboxEvent
from teaching_learning.assessments.models import AssessmentAttempt
from teaching_learning.config import get_settings
from teaching_learning.db import get_sessionmaker
from teaching_learning.tasks.models import TaskProgressEvent


class ResumeEnvelope(BaseModel):
    """Task 13-compatible, event-keyed workflow resume payload."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    kind: Literal["attempt_scored", "approval_decision", "wrong_book_selection"]
    task_id: UUID
    version_id: UUID
    payload: dict[str, JsonValue]
    v2_payload: dict[str, JsonValue] | None = None

    def workflow_payload(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "event_id": str(self.event_id),
            "task_id": str(self.task_id),
            "version_id": str(self.version_id),
            **self.payload,
        }

    def v2_workflow_payload(
        self, *, thread_id: str, actor_id: UUID
    ) -> dict[str, object]:
        """Adapt a persisted legacy envelope to the V2 resume-event contract."""

        normalized_thread = thread_id.strip()
        if not normalized_thread:
            raise ValueError("thread_id_required")
        event_type = {
            "approval_decision": "approval_decision",
            "attempt_scored": "attempt_scored",
            "wrong_book_selection": "wrong_book_selection",
        }[self.kind]
        payload = self.v2_payload if self.v2_payload is not None else self.payload
        return {
            "event_id": str(self.event_id),
            "thread_id": normalized_thread,
            "task_id": str(self.task_id),
            "version_id": str(self.version_id),
            "event_type": event_type,
            "actor_id": str(actor_id),
            "payload": payload,
        }


def approval_resume_envelope(
    event: ResumeOutboxEvent, approval: Approval
) -> ResumeEnvelope:
    return ResumeEnvelope(
        event_id=event.id,
        kind="approval_decision",
        task_id=event.task_id,
        version_id=event.content_version_id,
        payload={
            "decision": approval.decision.value,
            **(
                {"feedback": approval.feedback} if approval.feedback is not None else {}
            ),
        },
    )


def attempt_resume_envelope(
    attempt: AssessmentAttempt,
    version_id: UUID,
    *,
    wrong_question_ids: list[UUID] | None = None,
) -> ResumeEnvelope:
    return ResumeEnvelope(
        event_id=attempt.id,
        kind="attempt_scored",
        task_id=attempt.task_id,
        version_id=version_id,
        payload={
            "error_rate": float(attempt.error_rate),
            "evidence": {"attempt_id": str(attempt.id), "source": "server_scoring"},
        },
        v2_payload={
            "attempt_id": str(attempt.id),
            "scoring_version": 1,
            "error_rate": float(attempt.error_rate),
            "wrong_question_ids": [str(item) for item in (wrong_question_ids or [])],
        },
    )


def wrong_book_selection_resume_envelope(
    *,
    event_id: UUID,
    task_id: UUID,
    version_id: UUID,
    selected_wrong_question_ids: list[UUID],
) -> ResumeEnvelope:
    """把持久化选择转换为 V2 错题子图恢复信封。"""

    payload = {
        "selected_wrong_question_ids": [
            str(item) for item in selected_wrong_question_ids
        ]
    }
    return ResumeEnvelope(
        event_id=event_id,
        kind="wrong_book_selection",
        task_id=task_id,
        version_id=version_id,
        payload=payload,
        v2_payload=payload,
    )


def _lock_id(task_id: UUID) -> int:
    return int.from_bytes(
        hashlib.sha256(f"progress:{task_id}".encode()).digest()[:8],
        byteorder="big",
        signed=True,
    )


async def append_progress(
    session: AsyncSession,
    *,
    task_id: UUID,
    kind: str,
    data: dict[str, object],
    publish: bool = True,
) -> TaskProgressEvent:
    """Append a task-local event atomically, then best-effort wake listeners."""

    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": _lock_id(task_id)}
    )
    latest = await session.scalar(
        select(func.max(TaskProgressEvent.event_id)).where(
            TaskProgressEvent.task_id == task_id
        )
    )
    event = TaskProgressEvent(
        task_id=task_id,
        event_id=int(latest or 0) + 1,
        kind=kind,
        data=data,
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    if publish:
        await _wake(task_id, event.event_id)
    return event


async def _wake(task_id: UUID, event_id: int, redis_url: str | None = None) -> None:
    client = Redis.from_url(redis_url or str(get_settings().redis_url))
    try:
        await client.publish(f"task-progress:{task_id}", str(event_id))
    except RedisError:
        pass
    finally:
        await client.aclose()


async def _history(task_id: UUID, after: int) -> list[TaskProgressEvent]:
    async with get_sessionmaker()() as session:
        return list(
            await session.scalars(
                select(TaskProgressEvent)
                .where(
                    TaskProgressEvent.task_id == task_id,
                    TaskProgressEvent.event_id > after,
                )
                .order_by(TaskProgressEvent.event_id)
            )
        )


async def iter_progress_events(
    task_id: UUID,
    *,
    after_event_id: int,
    listen: bool = True,
    redis_url: str | None = None,
    keepalive_seconds: float = 15.0,
) -> AsyncIterator[TaskProgressEvent | None]:
    """Replay PostgreSQL history and use Redis only as a lossy wake signal."""

    cursor = max(after_event_id, 0)
    client: Redis | None = None
    pubsub = None
    if listen:
        try:
            client = Redis.from_url(redis_url or str(get_settings().redis_url))
            pubsub = client.pubsub()
            await pubsub.subscribe(f"task-progress:{task_id}")
        except RedisError:
            if pubsub is not None:
                await pubsub.aclose()
            if client is not None:
                await client.aclose()
            client = None
            pubsub = None
    try:
        while True:
            rows = await _history(task_id, cursor)
            for row in rows:
                cursor = row.event_id
                yield row
            if not listen:
                return
            if pubsub is None:
                await asyncio.sleep(min(keepalive_seconds, 1.0))
                yield None
                continue
            try:
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=keepalive_seconds
                )
            except RedisError:
                await pubsub.aclose()
                await client.aclose()  # type: ignore[union-attr]
                pubsub = None
                client = None
                continue
            if message is None:
                yield None
    finally:
        if pubsub is not None:
            await pubsub.aclose()
        if client is not None:
            await client.aclose()


def sse_message(event: TaskProgressEvent | None) -> str:
    if event is None:
        return ": keepalive\n\n"
    data = json.dumps(event.data, ensure_ascii=False, separators=(",", ":"))
    return f"id: {event.event_id}\nevent: {event.kind}\ndata: {data}\n\n"
