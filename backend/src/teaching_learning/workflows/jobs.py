"""Idempotent workflow deliveries and transactional outbox dispatch."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from typing import Protocol
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from langchain_core.runnables import RunnableLambda
from pydantic import JsonValue
from sqlalchemy import func, select, text

import teaching_learning.courses.models  # noqa: F401
import teaching_learning.knowledge.models  # noqa: F401
from teaching_learning.approvals.models import Approval, ContentType, ResumeOutboxEvent
from teaching_learning.approvals.service import create_content_version
from teaching_learning.artifacts.service import (
    ArtifactService,
    SqlAlchemyArtifactRepository,
)
from teaching_learning.assessments.models import (
    AssessmentAttempt,
    AttemptResumeOutbox,
    Exercise,
    ExerciseType,
    Task,
)
from teaching_learning.config import get_settings
from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.identity.models import User
from teaching_learning.providers.storage import LocalObjectStorage
from teaching_learning.shared.metrics import (
    observe_approval_wait,
    observe_task_duration,
    record_task_delivery_retry,
    record_task_failure,
    set_outbox_pending,
)
from teaching_learning.tasks.events import (
    ResumeEnvelope,
    append_progress,
    approval_resume_envelope,
    attempt_resume_envelope,
)
from teaching_learning.tasks.models import (
    TaskDelivery,
    TaskDispatchOutbox,
    TaskProgressEvent,
)
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)
from teaching_learning.workflows.parent_graph import build_parent_graph
from teaching_learning.workflows.runner import PostgresWorkflowRunner
from teaching_learning.workflows.student_graph import build_student_review_graph
from teaching_learning.workflows.teacher_graph import build_teacher_preparation_graph


class Runner(Protocol):
    async def invoke(
        self,
        *,
        profile: dict[str, object],
        task_input: dict[str, object],
        thread_id: str,
    ) -> object: ...

    async def resume(
        self, resume_payload: dict[str, object], *, thread_id: str
    ) -> object: ...


class SqlContentPersistence:
    """Persist Task 10/11 versions through the existing transactional service."""

    async def create_version(
        self,
        *,
        task_id: UUID,
        parent_version_id: UUID | None,
        content_type: ContentType,
        content: StudentReviewContent | TeacherMaterialContent,
        evidence: dict[str, JsonValue] | None = None,
        rejection_feedback: str | None,
    ) -> UUID:
        del evidence, rejection_feedback
        async with get_sessionmaker()() as session:
            version = await create_content_version(
                session,
                task_id=task_id,
                content_type=content_type,
                content=content,
                parent_version_id=parent_version_id,
            )
            if content_type is ContentType.STUDENT_REVIEW:
                existing_exercise = await session.scalar(
                    select(Exercise.id).where(Exercise.task_id == task_id).limit(1)
                )
                if existing_exercise is None:
                    session.add(
                        Exercise(
                            task_id=task_id,
                            version_id=version.id,
                            exercise_type=ExerciseType.OBJECTIVE,
                            prompt=(
                                "Which statement best summarizes the review material?"
                            ),
                            options=[
                                "The core concept is explained by the course material.",
                                "The course material contains no useful concept.",
                            ],
                            standard_answer=(
                                "The core concept is explained by the course material."
                            ),
                            rubric=None,
                            knowledge_point="core-concept",
                            max_score=10,
                        )
                    )
                    await session.commit()
            return version.id


def _runtime_graph(checkpointer: object) -> object:
    """Compose deterministic MVP nodes with real SQL persistence/checkpoints."""

    persistence = SqlContentPersistence()
    return build_parent_graph(
        understanding_graph=RunnableLambda(
            lambda state: {"needs_web_research": state.get("needs_web_research", False)}
        ),
        research_graph=RunnableLambda(lambda _state: {}),
        student_graph=build_student_review_graph(persistence),
        teacher_graph=build_teacher_preparation_graph(persistence),
        checkpointer=checkpointer,
    )


def postgres_runner() -> PostgresWorkflowRunner:
    url = str(get_settings().database_url).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    return PostgresWorkflowRunner(url, _runtime_graph)


def _task_lock_id(task_id: UUID) -> int:
    return int.from_bytes(
        hashlib.sha256(f"delivery:{task_id}".encode()).digest()[:8],
        byteorder="big",
        signed=True,
    )


def _profile(owner: User) -> dict[str, object]:
    return {
        "id": str(owner.id),
        "role": owner.role.value,
        "display_name": owner.display_name,
        "grade": owner.grade,
        "learning_level": owner.learning_level,
        "subject": owner.subject,
        "teaching_grade": owner.teaching_grade,
        "teaching_style": owner.teaching_style,
    }


async def run_delivery(
    task_id: UUID,
    delivery_id: UUID,
    *,
    runner: Runner,
    resume: ResumeEnvelope | None = None,
) -> dict[str, object]:
    """Run one delivery exactly once, keyed by delivery and resume event IDs."""

    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        lock_id = _task_lock_id(task_id)
        await session.execute(text("SELECT pg_advisory_lock(:id)"), {"id": lock_id})
        started = time.perf_counter()
        try:
            existing = await session.get(TaskDelivery, delivery_id)
            if existing is None and resume is not None:
                existing = await session.scalar(
                    select(TaskDelivery).where(
                        TaskDelivery.resume_event_id == resume.event_id
                    )
                )
            if existing is not None and existing.status == "completed":
                return dict(existing.result or {})
            task = await session.get(Task, task_id)
            if task is None:
                raise LookupError("task_not_found")
            owner = await session.get(User, task.owner_id)
            if owner is None or task.thread_id is None or task.input_snapshot is None:
                raise RuntimeError("task_runtime_invalid")
            if existing is None:
                existing = TaskDelivery(
                    delivery_id=delivery_id,
                    task_id=task_id,
                    resume_event_id=resume.event_id if resume else None,
                    status="running",
                )
                session.add(existing)
            else:
                existing.status = "running"
                existing.error = None
                record_task_delivery_retry()
            persisted_delivery_id = existing.delivery_id
            task.status = "running"
            task.error = None
            await session.commit()
            await append_progress(
                session,
                task_id=task_id,
                kind="running",
                data={"status": "running", "delivery_id": str(delivery_id)},
            )
            try:
                if resume is None:
                    raw_result = await runner.invoke(
                        profile=_profile(owner),
                        task_input=dict(task.input_snapshot),
                        thread_id=task.thread_id,
                    )
                    encoded = jsonable_encoder(raw_result)
                else:
                    resume_payload = resume.workflow_payload()
                    if resume.kind == "approval_decision":
                        waiting_since = await session.scalar(
                            select(TaskProgressEvent.created_at)
                            .where(
                                TaskProgressEvent.task_id == task_id,
                                TaskProgressEvent.kind == "waiting_approval",
                            )
                            .order_by(TaskProgressEvent.created_at.desc())
                            .limit(1)
                        )
                        if waiting_since is not None:
                            observe_approval_wait(
                                (utc_now() - waiting_since).total_seconds()
                            )
                    raw_result = await runner.resume(
                        resume_payload, thread_id=task.thread_id
                    )
                    encoded = jsonable_encoder(raw_result)
                    if not isinstance(encoded, dict):
                        raise RuntimeError("workflow_result_invalid")
                    result = dict(encoded)
                    result["resume_payload"] = resume_payload
                if resume is None:
                    if not isinstance(encoded, dict):
                        raise RuntimeError("workflow_result_invalid")
                    result = dict(encoded)
            except Exception as error:
                await session.rollback()
                task = await session.get(Task, task_id)
                delivery = await session.get(TaskDelivery, persisted_delivery_id)
                message = str(error)[:4000] or error.__class__.__name__
                failure_task_type = task.task_type if task is not None else None
                record_task_failure(task_type=failure_task_type or "unknown")
                observe_task_duration(
                    task_type=failure_task_type or "unknown",
                    status="failed",
                    seconds=time.perf_counter() - started,
                )
                if task is not None:
                    task.status = "failed"
                    task.error = message
                if delivery is not None:
                    delivery.status = "failed"
                    delivery.error = message
                    delivery.completed_at = utc_now()
                await session.commit()
                await append_progress(
                    session,
                    task_id=task_id,
                    kind="failed",
                    data={"status": "failed", "error": message},
                )
                raise
            public_status = str(result.get("status", "completed"))
            if public_status not in {
                "waiting_answer",
                "waiting_approval",
                "completed",
                "needs_attention",
            }:
                public_status = "completed"
            completed_version_id = result.get("approved_version_id") or result.get(
                "version_id"
            )
            if public_status == "completed" and isinstance(completed_version_id, str):
                await ArtifactService(
                    SqlAlchemyArtifactRepository(session),
                    LocalObjectStorage(get_settings().storage_root),
                ).render_approved(UUID(completed_version_id), owner.id)
            task = await session.get(Task, task_id)
            delivery = await session.get(TaskDelivery, persisted_delivery_id)
            assert task is not None and delivery is not None
            task.status = public_status
            task.error = None
            version_id = result.get("version_id")
            if isinstance(version_id, str):
                task.version_id = UUID(version_id)
            delivery.status = "completed"
            delivery.result = result
            delivery.completed_at = utc_now()
            await session.commit()
            await append_progress(
                session,
                task_id=task_id,
                kind=public_status,
                data={"status": public_status},
            )
            observe_task_duration(
                task_type=task.task_type or "unknown",
                status=public_status,
                seconds=time.perf_counter() - started,
            )
            return result
        finally:
            await session.execute(
                text("SELECT pg_advisory_unlock(:id)"), {"id": lock_id}
            )


PublishDelivery = Callable[[UUID, UUID], None]


async def dispatch_pending(publish: PublishDelivery, *, batch_size: int = 20) -> int:
    """Publish locked pending rows; replay after ambiguous failure is delivery-safe."""

    sent = 0
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        rows = list(
            await session.scalars(
                select(TaskDispatchOutbox)
                .where(TaskDispatchOutbox.status == "pending")
                .order_by(TaskDispatchOutbox.created_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for row in rows:
            try:
                publish(row.task_id, row.delivery_id)
            except Exception as error:
                row.attempts += 1
                row.last_error = (str(error) or error.__class__.__name__)[:4000]
            else:
                row.status = "published"
                row.attempts += 1
                row.last_error = None
                row.published_at = utc_now()
                sent += 1
        remaining = await session.scalar(
            select(func.count())
            .select_from(TaskDispatchOutbox)
            .where(TaskDispatchOutbox.status == "pending")
        )
        set_outbox_pending(int(remaining or 0))
        await session.commit()
    return sent


async def dispatch_resume_pending(
    publish: Callable[[UUID, UUID, ResumeEnvelope], None], *, batch_size: int = 20
) -> int:
    """Publish approval resumes under row locks; event IDs make replay safe."""

    sent = 0
    async with get_sessionmaker()() as session:
        rows = list(
            (
                await session.execute(
                    select(ResumeOutboxEvent, Approval)
                    .join(Approval, Approval.id == ResumeOutboxEvent.approval_id)
                    .where(ResumeOutboxEvent.status == "pending")
                    .order_by(ResumeOutboxEvent.created_at)
                    .limit(batch_size)
                    .with_for_update(of=ResumeOutboxEvent, skip_locked=True)
                )
            ).tuples()
        )
        for outbox, approval in rows:
            publish(
                outbox.task_id,
                uuid4(),
                approval_resume_envelope(outbox, approval),
            )
            outbox.status = "published"
            sent += 1
        await session.commit()
    return sent


async def dispatch_attempt_resume_pending(
    publish: Callable[[UUID, UUID, ResumeEnvelope], None], *, batch_size: int = 20
) -> int:
    """Publish scored-attempt resumes from their transactional outbox."""

    sent = 0
    async with get_sessionmaker()() as session:
        rows = list(
            (
                await session.execute(
                    select(AttemptResumeOutbox, AssessmentAttempt)
                    .join(
                        AssessmentAttempt,
                        AssessmentAttempt.id == AttemptResumeOutbox.attempt_id,
                    )
                    .where(AttemptResumeOutbox.status == "pending")
                    .order_by(AttemptResumeOutbox.created_at)
                    .limit(batch_size)
                    .with_for_update(of=AttemptResumeOutbox, skip_locked=True)
                )
            ).tuples()
        )
        for outbox, attempt in rows:
            publish(
                outbox.task_id,
                uuid4(),
                attempt_resume_envelope(attempt, outbox.version_id),
            )
            outbox.status = "published"
            sent += 1
        await session.commit()
    return sent
