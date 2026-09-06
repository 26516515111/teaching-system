"""Worker delivery and resume idempotency against PostgreSQL."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest_asyncio
from sqlalchemy import func, select, text

from teaching_learning.approvals.models import ResumeOutboxEvent
from teaching_learning.approvals.schemas import ApprovalRequest
from teaching_learning.approvals.service import approve_content
from teaching_learning.assessments.models import Task
from teaching_learning.courses.models import Course
from teaching_learning.db import get_engine, get_sessionmaker, utc_now
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.providers.fake import FakeEmbeddingProvider
from teaching_learning.providers.storage import LocalObjectStorage
from teaching_learning.tasks.events import ResumeEnvelope
from teaching_learning.tasks.models import (
    ManualReviewResumeOutbox,
    TaskDelivery,
    TaskDispatchOutbox,
    TaskProgressEvent,
)
from teaching_learning.tasks.service import create_task
from teaching_learning.workflows import jobs
from teaching_learning.workflows.jobs import (
    ManualReviewEnvelope,
    dispatch_manual_review_resume_pending,
    dispatch_resume_pending,
    run_delivery,
)
from tests.factories import create_waiting_approval_task


class CountingRunner:
    def __init__(self) -> None:
        self.invocations = 0
        self.resumes = 0

    async def invoke(self, **_: object) -> dict[str, object]:
        self.invocations += 1
        return {"status": "completed"}

    async def resume(self, *_: object, **__: object) -> dict[str, object]:
        self.resumes += 1
        return {"status": "completed"}


@pytest_asyncio.fixture(autouse=True)
async def clean_worker_tables() -> AsyncIterator[None]:
    async with get_engine().begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE task_progress_events, task_deliveries, "
                "manual_review_resume_outbox, task_dispatch_outbox, "
                "resume_outbox_events, audit_events, approvals, "
                "artifacts, exercises, content_versions, tasks, course_memberships, "
                "courses, refresh_tokens, users CASCADE"
            )
        )
    yield


async def _persist_teacher_task() -> UUID:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        owner = User(
            email=f"{uuid4()}@example.test",
            username=f"u_{uuid4().hex[:12]}",
            password_digest="x",
            role=UserRole.TEACHER,
            display_name="Teacher",
            subject="Physics",
            teaching_grade="Grade 10",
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
        return task.id


async def _persist_pending_document(storage: LocalObjectStorage) -> UUID:
    data = b"Newton's laws connect force, mass, and acceleration."
    async with get_sessionmaker()() as session:
        owner = User(
            email=f"{uuid4()}@example.test",
            username=f"u_{uuid4().hex[:12]}",
            password_digest="x",
            role=UserRole.TEACHER,
            display_name="Teacher",
            subject="Physics",
            teaching_grade="Grade 10",
            teaching_style="guided",
        )
        session.add(owner)
        await session.flush()
        course = Course(
            teacher_id=owner.id,
            name="Mechanics",
            subject="Physics",
            grade="Grade 10",
            invite_digest=uuid4().hex + uuid4().hex,
            invite_rotated_at=utc_now(),
        )
        session.add(course)
        await session.flush()
        document = Document(
            course_id=course.id,
            uploader_id=owner.id,
            original_filename="newton.txt",
            mime_type="text/plain",
            content_hash=hashlib.sha256(data).hexdigest(),
            storage_key=storage.put_bytes("newton.txt", data),
            state=DocumentState.PENDING,
        )
        session.add(document)
        await session.commit()
        return document.id


async def test_stale_published_queued_task_is_republished_with_same_delivery() -> None:
    task_id = await _persist_teacher_task()
    stale_published_at = utc_now() - timedelta(minutes=2)
    async with get_sessionmaker()() as session:
        outbox = await session.scalar(
            select(TaskDispatchOutbox).where(TaskDispatchOutbox.task_id == task_id)
        )
        assert outbox is not None
        delivery_id = outbox.delivery_id
        outbox.status = "published"
        outbox.attempts = 1
        outbox.published_at = stale_published_at
        await session.commit()

    published: list[tuple[UUID, UUID]] = []
    sent = await jobs.recover_stale_queued(
        lambda published_task_id, published_delivery_id: published.append(
            (published_task_id, published_delivery_id)
        ),
        stale_before=utc_now() - timedelta(minutes=1),
    )

    assert sent == 1
    assert published == [(task_id, delivery_id)]
    async with get_sessionmaker()() as session:
        outbox = await session.scalar(
            select(TaskDispatchOutbox).where(TaskDispatchOutbox.task_id == task_id)
        )
        assert outbox is not None
        assert outbox.attempts == 2
        assert outbox.published_at is not None
        assert outbox.published_at > stale_published_at


async def test_pending_document_is_processed_by_background_worker(
    tmp_path: Path,
) -> None:
    storage = LocalObjectStorage(tmp_path)
    document_id = await _persist_pending_document(storage)

    processed = await jobs.process_pending_documents(
        storage=storage,
        embedding_provider=FakeEmbeddingProvider(),
    )

    assert processed == 1
    async with get_sessionmaker()() as session:
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.state == DocumentState.READY
        assert (
            await session.scalar(
                select(func.count(DocumentChunk.id)).where(
                    DocumentChunk.document_id == document_id
                )
            )
            or 0
        ) > 0


async def test_duplicate_delivery_returns_existing_result_without_rerunning() -> None:
    task_id = await _persist_teacher_task()
    delivery_id = uuid4()
    runner = CountingRunner()

    first = await run_delivery(task_id, delivery_id, runner=runner)
    second = await run_delivery(task_id, delivery_id, runner=runner)

    assert first == second
    assert runner.invocations == 1
    async with get_sessionmaker()() as session:
        assert (
            await session.scalar(
                select(func.count(TaskDelivery.delivery_id)).where(
                    TaskDelivery.delivery_id == delivery_id
                )
            )
            == 1
        )


async def test_deleted_task_delivery_is_acknowledged_without_side_effects() -> None:
    task_id = await _persist_teacher_task()
    async with get_sessionmaker()() as session:
        task = await session.get(Task, task_id)
        assert task is not None
        task.status = "completed"
        task.deleted_at = utc_now()
        task.deleted_by_id = task.owner_id
        await session.commit()
        progress_count = await session.scalar(
            select(func.count(TaskProgressEvent.id)).where(
                TaskProgressEvent.task_id == task_id
            )
        )

    runner = CountingRunner()
    first = await run_delivery(task_id, uuid4(), runner=runner)
    second = await run_delivery(task_id, uuid4(), runner=runner)

    assert first == second == {"status": "deleted"}
    assert runner.invocations == 0
    assert runner.resumes == 0
    async with get_sessionmaker()() as session:
        task = await session.get(Task, task_id)
        assert task is not None
        assert task.status == "completed"
        assert task.deleted_at is not None
        assert (
            await session.scalar(
                select(func.count(TaskDelivery.delivery_id)).where(
                    TaskDelivery.task_id == task_id
                )
            )
            == 0
        )
        assert (
            await session.scalar(
                select(func.count(TaskProgressEvent.id)).where(
                    TaskProgressEvent.task_id == task_id
                )
            )
            == progress_count
        )


async def test_duplicate_resume_event_is_consumed_once_and_feedback_survives() -> None:
    task_id = await _persist_teacher_task()
    runner = CountingRunner()
    envelope = ResumeEnvelope(
        event_id=uuid4(),
        kind="approval_decision",
        task_id=task_id,
        version_id=uuid4(),
        payload={"decision": "rejected", "feedback": "add worked examples"},
    )

    first = await run_delivery(task_id, uuid4(), runner=runner, resume=envelope)
    second = await run_delivery(task_id, uuid4(), runner=runner, resume=envelope)

    assert first == second
    assert runner.resumes == 1
    assert first["resume_payload"]["feedback"] == "add worked examples"


async def test_duplicate_manual_review_event_reinvokes_once_with_feedback() -> None:
    task_id = await _persist_teacher_task()
    async with get_sessionmaker()() as session:
        session.add(
            TaskDelivery(
                delivery_id=uuid4(),
                task_id=task_id,
                status="completed",
                result={
                    "status": "needs_attention",
                    "quality_issues": ["lesson_section_without_slide"],
                    "attention_summary": "草稿质量检查未通过。",
                    "draft_content": {"title": "failed draft"},
                },
                completed_at=utc_now(),
            )
        )
        await session.commit()

    class CapturingRunner(CountingRunner):
        def __init__(self) -> None:
            super().__init__()
            self.task_inputs: list[dict[str, object]] = []

        async def invoke(self, **kwargs: object) -> dict[str, object]:
            self.invocations += 1
            self.task_inputs.append(dict(kwargs["task_input"]))  # type: ignore[arg-type]
            return {"status": "completed"}

    runner = CapturingRunner()
    manual_review = ManualReviewEnvelope(
        event_id=uuid4(), feedback="Keep the equations and regenerate."
    )

    first = await run_delivery(
        task_id, uuid4(), runner=runner, manual_review=manual_review
    )
    second = await run_delivery(
        task_id, uuid4(), runner=runner, manual_review=manual_review
    )

    assert first == second
    assert runner.invocations == 1
    assert runner.resumes == 0
    assert runner.task_inputs[0]["manual_review_feedback"] == manual_review.feedback
    assert runner.task_inputs[0]["quality_attempts"] == 0
    assert runner.task_inputs[0]["quality_issues"] == []
    assert runner.task_inputs[0]["attention_summary"] is None
    assert runner.task_inputs[0]["quality_feedback"] == ["lesson_section_without_slide"]
    assert runner.task_inputs[0]["draft_content"] == {"title": "failed draft"}


async def test_manual_review_dispatcher_publishes_persisted_feedback() -> None:
    task_id = await _persist_teacher_task()
    async with get_sessionmaker()() as session:
        outbox = ManualReviewResumeOutbox(
            task_id=task_id,
            actor_id=(await session.get(Task, task_id)).owner_id,  # type: ignore[union-attr]
            feedback="Check citations.",
            idempotency_key="manual-dispatch",
            request_hash="a" * 64,
            status="pending",
        )
        session.add(outbox)
        await session.commit()
        event_id = outbox.id

    published: list[tuple[UUID, ManualReviewEnvelope]] = []
    sent = await dispatch_manual_review_resume_pending(
        lambda published_task_id, _delivery_id, envelope: published.append(
            (published_task_id, envelope)
        )
    )

    assert sent == 1
    assert published == [
        (task_id, ManualReviewEnvelope(event_id=event_id, feedback="Check citations."))
    ]


async def test_dispatcher_loads_feedback_without_outbox_copy() -> None:
    async with get_sessionmaker()() as session:
        owner = User(
            email=f"{uuid4()}@example.test",
            username=f"u_{uuid4().hex[:12]}",
            password_digest="x",
            role=UserRole.STUDENT,
            display_name="Student",
        )
        session.add(owner)
        await session.flush()
        task = await create_waiting_approval_task(session, owner_id=owner.id)
        assert task.version_id is not None
        await approve_content(
            session,
            owner,
            task_id=task.id,
            idempotency_key="dispatcher-feedback",
            request=ApprovalRequest(
                version_id=task.version_id,
                decision="rejected",
                feedback="add worked examples",
            ),
        )
        payload = await session.scalar(select(ResumeOutboxEvent.payload))

    assert payload is not None
    assert "feedback" not in payload
    published: list[ResumeEnvelope] = []

    sent = await dispatch_resume_pending(
        lambda _task_id, _delivery_id, envelope: published.append(envelope)
    )

    assert sent == 1
    assert published[0].workflow_payload()["feedback"] == "add worked examples"


async def test_failed_delivery_is_recorded_and_task_can_be_retried() -> None:
    class FailingRunner(CountingRunner):
        async def invoke(self, **_: object) -> dict[str, object]:
            self.invocations += 1
            raise RuntimeError("provider unavailable")

    task_id = await _persist_teacher_task()
    runner = FailingRunner()
    try:
        await run_delivery(task_id, uuid4(), runner=runner)
    except RuntimeError as error:
        assert str(error) == "provider unavailable"
    else:
        raise AssertionError("delivery should fail")

    async with get_sessionmaker()() as session:
        task = await session.get(Task, task_id)
        assert task is not None
        assert task.status == "failed"
        assert task.error == "provider unavailable"


async def test_failed_resume_can_retry_with_new_delivery_id() -> None:
    class FailOnceRunner(CountingRunner):
        async def resume(self, *_: object, **__: object) -> dict[str, object]:
            self.resumes += 1
            if self.resumes == 1:
                raise RuntimeError("temporary resume failure")
            return {"status": "completed"}

    task_id = await _persist_teacher_task()
    runner = FailOnceRunner()
    envelope = ResumeEnvelope(
        event_id=uuid4(),
        kind="approval_decision",
        task_id=task_id,
        version_id=uuid4(),
        payload={"decision": "approved"},
    )
    try:
        await run_delivery(task_id, uuid4(), runner=runner, resume=envelope)
    except RuntimeError as error:
        assert str(error) == "temporary resume failure"
    else:
        raise AssertionError("first resume should fail")

    result = await run_delivery(task_id, uuid4(), runner=runner, resume=envelope)

    assert result["status"] == "completed"
    assert runner.resumes == 2
