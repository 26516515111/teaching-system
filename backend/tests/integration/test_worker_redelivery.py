"""Worker delivery and resume idempotency against PostgreSQL."""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest_asyncio
from sqlalchemy import func, select, text
from tests.factories import create_waiting_approval_task

from teaching_learning.approvals.models import ResumeOutboxEvent
from teaching_learning.approvals.schemas import ApprovalRequest
from teaching_learning.approvals.service import approve_content
from teaching_learning.assessments.models import Task
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import User, UserRole
from teaching_learning.tasks.events import ResumeEnvelope
from teaching_learning.tasks.models import TaskDelivery
from teaching_learning.tasks.service import create_task
from teaching_learning.workflows.jobs import dispatch_resume_pending, run_delivery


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
                "task_dispatch_outbox, resume_outbox_events, audit_events, approvals, "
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
