"""Idempotent workflow deliveries and transactional outbox dispatch."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, ConfigDict, Field, JsonValue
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
    Answer,
    AssessmentAttempt,
    AttemptResumeOutbox,
    Exercise,
    ExerciseType,
    Task,
)
from teaching_learning.config import get_settings
from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.identity.models import User
from teaching_learning.knowledge.models import Document, DocumentState
from teaching_learning.providers.embeddings import EmbeddingProvider
from teaching_learning.providers.storage import LocalObjectStorage, ObjectStorage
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
    ManualReviewResumeOutbox,
    TaskDelivery,
    TaskDispatchOutbox,
    TaskProgressEvent,
)
from teaching_learning.workflows.common.capabilities.ingestion_graph import (
    IngestionDependencies,
    build_ingestion_graph,
)
from teaching_learning.workflows.common.jobs import (
    WorkflowDeliveryRunner,
    publish_outbox_batch,
    run_workflow_delivery,
)
from teaching_learning.workflows.common.runner import PostgresWorkflowRunner
from teaching_learning.workflows.common.runtime import WorkflowRuntime
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)
from teaching_learning.workflows.legacy.parent_graph import build_parent_graph
from teaching_learning.workflows.legacy.student_review_graph import (
    build_student_review_graph,
)
from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from teaching_learning.workflows.student.review_content_graph import (
    build_review_content_graph,
    build_review_material_graph,
)
from teaching_learning.workflows.student.self_exercise_graph import (
    build_self_exercise_graph,
)
from teaching_learning.workflows.student.student_parent_graph import (
    build_student_parent_graph,
)
from teaching_learning.workflows.student.teacher_homework_graph import (
    build_teacher_homework_graph,
)
from teaching_learning.workflows.teacher.exercise_graph import (
    build_teacher_exercise_graph,
)
from teaching_learning.workflows.teacher.lesson_plan_graph import (
    build_lesson_plan_graph,
)
from teaching_learning.workflows.teacher.teacher_parent_graph import (
    build_teacher_parent_graph,
)

Runner = WorkflowDeliveryRunner


class ManualReviewEnvelope(BaseModel):
    """Persisted operator feedback used to rerun a terminal delivery once."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    feedback: str = Field(min_length=1, max_length=4000)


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


def _workflow_runtime() -> WorkflowRuntime:
    """Build the one runtime seam for legacy and role-specific graphs."""

    if not get_settings().workflow_architecture_v2:
        return WorkflowRuntime.legacy(_runtime_graph)

    persistence = SqlContentPersistence()
    understanding: Any = RunnableLambda(lambda _state: {"needs_web_research": False})
    research: Any = RunnableLambda(lambda _state: {})
    teacher_lesson = build_teacher_preparation_graph(persistence)
    student_review = build_review_material_graph(persistence)

    def teacher_factory(checkpointer: Any) -> Any:
        lesson = build_lesson_plan_graph(
            understanding_graph=understanding,
            research_graph=research,
            lesson_plan_graph=teacher_lesson,
        )
        return build_teacher_parent_graph(
            lesson_plan_graph=lesson,
            teacher_exercise_graph=build_teacher_exercise_graph(),
            checkpointer=checkpointer,
        )

    def student_factory(checkpointer: Any) -> Any:
        review = build_review_content_graph(
            understanding_graph=understanding,
            research_graph=research,
            review_graph=student_review,
        )
        return build_student_parent_graph(
            review_material_graph=review,
            teacher_homework_graph=build_teacher_homework_graph(),
            self_exercise_graph=build_self_exercise_graph(),
            checkpointer=checkpointer,
        )

    runtime = WorkflowRuntime(
        legacy_factory=_runtime_graph,
        teacher_factory=teacher_factory,
        student_factory=student_factory,
    )
    return runtime


def postgres_runner() -> PostgresWorkflowRunner:
    url = str(get_settings().database_url).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    return PostgresWorkflowRunner(url, _workflow_runtime())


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
    manual_review: ManualReviewEnvelope | None = None,
) -> dict[str, object]:
    """Run one delivery exactly once, keyed by delivery and resume event IDs."""

    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        lock_id = _task_lock_id(task_id)
        await session.execute(text("SELECT pg_advisory_lock(:id)"), {"id": lock_id})
        started = time.perf_counter()
        try:
            existing = await session.get(TaskDelivery, delivery_id)
            resume_event_id = (
                resume.event_id
                if resume is not None
                else manual_review.event_id
                if manual_review is not None
                else None
            )
            if existing is None and resume_event_id is not None:
                existing = await session.scalar(
                    select(TaskDelivery).where(
                        TaskDelivery.resume_event_id == resume_event_id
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
                    resume_event_id=resume_event_id,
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
                    task_input = dict(task.input_snapshot)
                    if manual_review is not None:
                        previous = await session.scalar(
                            select(TaskDelivery)
                            .where(
                                TaskDelivery.task_id == task_id,
                                TaskDelivery.status == "completed",
                                TaskDelivery.resume_event_id.is_(None),
                            )
                            .order_by(
                                TaskDelivery.completed_at.desc(),
                                TaskDelivery.delivery_id.desc(),
                            )
                            .limit(1)
                        )
                        diagnostics = previous.result if previous is not None else None
                        raw_issues = (
                            diagnostics.get("quality_issues", [])
                            if isinstance(diagnostics, dict)
                            else []
                        )
                        quality_feedback = (
                            [item for item in raw_issues if isinstance(item, str)]
                            if isinstance(raw_issues, list)
                            else []
                        )
                        task_input.update(
                            {
                                "manual_review_feedback": manual_review.feedback,
                                "quality_attempts": 0,
                                "quality_issues": [],
                                "attention_summary": None,
                                "quality_feedback": quality_feedback,
                            }
                        )
                    raw_result = await run_workflow_delivery(
                        runner,
                        profile=_profile(owner),
                        task_input=task_input,
                        thread_id=task.thread_id,
                    )
                    encoded = jsonable_encoder(raw_result)
                else:
                    raw_architecture_version = task.input_snapshot.get(
                        "workflow_architecture_version"
                    )
                    architecture_version = (
                        raw_architecture_version
                        if isinstance(raw_architecture_version, int)
                        else None
                    )
                    if architecture_version == 2:
                        if task.thread_id is None:
                            raise ValueError("thread_id_required")
                        resume_payload = resume.v2_workflow_payload(
                            thread_id=task.thread_id,
                            actor_id=owner.id,
                        )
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
                    if isinstance(runner, PostgresWorkflowRunner):
                        raw_result = await runner.resume(
                            resume_payload,
                            thread_id=task.thread_id,
                            role=owner.role.value,
                            architecture_version=architecture_version,
                        )
                    else:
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
            progress_data: dict[str, object] = {"status": public_status}
            waiting_reason = result.get("waiting_reason")
            if isinstance(waiting_reason, str) and waiting_reason in {
                "answer_required",
                "homework_attempt_required",
                "self_exercise_attempt_required",
                "approval_required",
                "review_approval_required",
                "teacher_confirmation_required",
                "wrong_book_selection_required",
            }:
                progress_data["waiting_reason"] = waiting_reason
            action_context = result.get("action_context")
            if (
                isinstance(action_context, dict)
                and isinstance(action_context.get("wrong_question_ids"), list)
                and all(
                    isinstance(item, str)
                    for item in action_context["wrong_question_ids"]
                )
            ):
                progress_data["action_context"] = {
                    "wrong_question_ids": action_context["wrong_question_ids"]
                }
            await append_progress(
                session,
                task_id=task_id,
                kind=public_status,
                data=progress_data,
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


async def recover_stale_queued(
    publish: PublishDelivery,
    *,
    stale_before: datetime,
    batch_size: int = 20,
) -> int:
    """Republish queued tasks whose original outbox delivery became stale."""

    sent = 0
    async with get_sessionmaker()() as session:
        rows = list(
            await session.scalars(
                select(TaskDispatchOutbox)
                .join(Task, Task.id == TaskDispatchOutbox.task_id)
                .where(
                    TaskDispatchOutbox.status == "published",
                    TaskDispatchOutbox.published_at <= stale_before,
                    Task.status == "queued",
                )
                .order_by(TaskDispatchOutbox.published_at)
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
                row.attempts += 1
                row.last_error = None
                row.published_at = utc_now()
                sent += 1
        await session.commit()
    return sent


async def process_pending_documents(
    *,
    storage: ObjectStorage,
    embedding_provider: EmbeddingProvider,
    batch_size: int = 10,
) -> int:
    """Process a locked batch of documents through the common ingestion graph."""

    processed = 0
    async with get_sessionmaker()() as session:
        document_ids = list(
            await session.scalars(
                select(Document.id)
                .where(Document.state == DocumentState.PENDING)
                .order_by(Document.created_at, Document.id)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for document_id in document_ids:
            await build_ingestion_graph(
                IngestionDependencies(
                    session=session,
                    storage=storage,
                    embedding_provider=embedding_provider,
                )
            ).ainvoke({"document_id": document_id})
            processed += 1
    return processed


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
        sent = publish_outbox_batch(
            rows,
            publish=lambda item: publish(
                item[0].task_id,
                uuid4(),
                approval_resume_envelope(item[0], item[1]),
            ),
            mark_published=lambda item: setattr(item[0], "status", "published"),
        )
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
        attempt_ids = [item[1].id for item in rows]
        wrong_by_attempt: dict[UUID, list[UUID]] = {
            attempt_id: [] for attempt_id in attempt_ids
        }
        if attempt_ids:
            wrong_rows = (
                await session.execute(
                    select(Answer.attempt_id, Answer.exercise_id)
                    .where(
                        Answer.attempt_id.in_(attempt_ids),
                        Answer.score < Answer.possible,
                    )
                    .order_by(Answer.attempt_id, Answer.exercise_id)
                )
            ).tuples()
            for attempt_id, exercise_id in wrong_rows:
                wrong_by_attempt[attempt_id].append(exercise_id)
        sent = publish_outbox_batch(
            rows,
            publish=lambda item: publish(
                item[0].task_id,
                uuid4(),
                attempt_resume_envelope(
                    item[1],
                    item[0].version_id,
                    wrong_question_ids=wrong_by_attempt[item[1].id],
                ),
            ),
            mark_published=lambda item: setattr(item[0], "status", "published"),
        )
        await session.commit()
    return sent


async def dispatch_manual_review_resume_pending(
    publish: Callable[[UUID, UUID, ManualReviewEnvelope], None],
    *,
    batch_size: int = 20,
) -> int:
    """Publish persisted manual-review feedback from its transactional outbox."""

    async with get_sessionmaker()() as session:
        rows = list(
            await session.scalars(
                select(ManualReviewResumeOutbox)
                .where(ManualReviewResumeOutbox.status == "pending")
                .order_by(ManualReviewResumeOutbox.created_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        sent = publish_outbox_batch(
            rows,
            publish=lambda row: publish(
                row.task_id,
                uuid4(),
                ManualReviewEnvelope(event_id=row.id, feedback=row.feedback),
            ),
            mark_published=lambda row: setattr(row, "status", "published"),
        )
        await session.commit()
    return sent
