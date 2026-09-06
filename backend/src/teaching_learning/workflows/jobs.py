"""生产 workflow runtime 装配与幂等 delivery 协调入口。"""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from langchain_core.runnables import RunnableLambda
from pydantic import JsonValue
from sqlalchemy import select, text

import teaching_learning.courses.models  # noqa: F401
import teaching_learning.knowledge.models  # noqa: F401
from teaching_learning.approvals.models import ContentType, ContentVersion
from teaching_learning.approvals.service import create_content_version
from teaching_learning.artifacts.service import (
    ArtifactService,
    SqlAlchemyArtifactRepository,
)
from teaching_learning.assessments.models import Exercise, ExerciseType, Task
from teaching_learning.config import get_settings
from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.identity.models import User
from teaching_learning.learning_profiles.service import read_student_learning_profile
from teaching_learning.memory.backend import build_memory_backend
from teaching_learning.memory.episodic import EpisodicMemory
from teaching_learning.memory.models import MemoryWorkOutbox
from teaching_learning.memory.schemas import EpisodeQuery
from teaching_learning.memory.scope import AuthenticatedMemoryScopeFactory
from teaching_learning.memory.semantic import SemanticMemory
from teaching_learning.providers.runtime import (
    chat_provider,
    embedding_provider,
    object_storage,
)
from teaching_learning.shared.metrics import (
    observe_approval_wait,
    observe_task_duration,
    record_task_delivery_retry,
    record_task_failure,
)
from teaching_learning.shared.workflow_logging import emit_workflow_event
from teaching_learning.tasks.events import ResumeEnvelope, append_progress
from teaching_learning.tasks.models import TaskDelivery, TaskProgressEvent
from teaching_learning.workflows.common.jobs import (
    WorkflowDeliveryRunner,
    run_workflow_delivery,
)
from teaching_learning.workflows.common.runner import PostgresWorkflowRunner
from teaching_learning.workflows.common.runtime import WorkflowRuntime
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)
from teaching_learning.workflows.exercise_generation import (
    ChatExerciseGenerator,
    DeterministicExerciseGenerator,
    SqlCourseContextLoader,
)
from teaching_learning.workflows.exercise_store import SqlExerciseSetStore
from teaching_learning.workflows.ingestion_jobs import (
    process_pending_documents as process_pending_documents,
)
from teaching_learning.workflows.legacy.generators import (
    make_teacher_content_generator,
)
from teaching_learning.workflows.legacy.parent_graph import build_parent_graph
from teaching_learning.workflows.legacy.student_review_graph import (
    build_student_review_graph,
)
from teaching_learning.workflows.legacy.teacher_nodes import generate_teacher_content
from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from teaching_learning.workflows.outbox_jobs import (
    ManualReviewEnvelope as ManualReviewEnvelope,
)
from teaching_learning.workflows.outbox_jobs import (
    dispatch_attempt_resume_pending as dispatch_attempt_resume_pending,
)
from teaching_learning.workflows.outbox_jobs import (
    dispatch_manual_review_resume_pending as dispatch_manual_review_resume_pending,
)
from teaching_learning.workflows.outbox_jobs import (
    dispatch_pending as dispatch_pending,
)
from teaching_learning.workflows.outbox_jobs import (
    dispatch_resume_pending as dispatch_resume_pending,
)
from teaching_learning.workflows.outbox_jobs import (
    dispatch_wrong_book_selection_pending as dispatch_wrong_book_selection_pending,
)
from teaching_learning.workflows.outbox_jobs import (
    recover_stale_queued as recover_stale_queued,
)
from teaching_learning.workflows.student.review_agent import (
    ChatReviewGenerator,
    deterministic_review_generator,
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
from teaching_learning.workflows.wrong_book_store import SqlWrongBookStore

Runner = WorkflowDeliveryRunner


class SqlContentPersistence:
    """持久化复习/备课版本；输入草稿和证据，输出版本 ID，下一跳进入审批或完成。"""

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
        async with get_sessionmaker()() as session:
            version = await create_content_version(
                session,
                task_id=task_id,
                content_type=content_type,
                content=content,
                parent_version_id=parent_version_id,
                audit_metadata={
                    **(evidence or {}),
                    **(
                        {"rejection_feedback": rejection_feedback}
                        if rejection_feedback
                        else {}
                    ),
                },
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
                            prompt="下列哪一项最准确概括课程资料的核心概念？",
                            options=[
                                "课程资料解释了核心概念。",
                                "课程资料没有可用概念。",
                            ],
                            standard_answer="课程资料解释了核心概念。",
                            rubric=None,
                            knowledge_point="核心概念",
                            max_score=10,
                        )
                    )
            await session.commit()
            return version.id


def _runtime_graph(checkpointer: object) -> object:
    """Compose deterministic MVP nodes with real SQL persistence/checkpoints."""

    persistence = SqlContentPersistence()
    teacher_generator, llm_invoked = _teacher_generation_runtime(get_settings())
    return build_parent_graph(
        understanding_graph=RunnableLambda(
            lambda state: {"needs_web_research": state.get("needs_web_research", False)}
        ),
        research_graph=RunnableLambda(lambda _state: {}),
        student_graph=build_student_review_graph(persistence),
        teacher_graph=build_teacher_preparation_graph(
            persistence, generator=teacher_generator, llm_invoked=llm_invoked
        ),
        checkpointer=checkpointer,
    )


def _teacher_generation_runtime(settings: Any) -> tuple[Any, bool]:
    """输入 runtime 配置，输出教案生成器和真实 LLM 调用标记。"""

    # legacy 和 V2 共用装配，避免旧任务恢复时退回占位生成器。
    if settings.fake_providers:
        return generate_teacher_content, False
    return make_teacher_content_generator(chat_provider(settings)), True


def _workflow_runtime() -> WorkflowRuntime:
    """装配唯一生产 runtime；输入配置，输出按角色隔离且依赖完整的工作流。"""

    if not get_settings().workflow_architecture_v2:
        return WorkflowRuntime.legacy(_runtime_graph)

    # 输入运行配置和 provider；输出按角色装配的 V2 runtime；
    # 下一跳由 Postgres runner 执行。
    persistence = SqlContentPersistence()
    settings = get_settings()
    understanding: Any = RunnableLambda(lambda _state: {"needs_web_research": False})
    research: Any = RunnableLambda(lambda _state: {})
    teacher_generator, llm_invoked = _teacher_generation_runtime(settings)
    teacher_lesson = build_teacher_preparation_graph(
        persistence,
        generator=teacher_generator,
        llm_invoked=llm_invoked,
    )

    async def student_search_tool(query: str) -> list[dict[str, object]]:
        result = await research.ainvoke({"search_query": query})
        sources = result.get("web_sources", []) if isinstance(result, dict) else []
        return [item for item in sources if isinstance(item, dict)]

    embeddings = embedding_provider(settings)
    context_loader = SqlCourseContextLoader(embeddings)

    async def student_profile_reader(**kwargs: Any) -> Any:
        async with get_sessionmaker()() as session:
            return await read_student_learning_profile(session, **kwargs)

    student_review = build_review_material_graph(
        persistence,
        search_tool=student_search_tool,
        context_loader=context_loader,
        generator=(
            deterministic_review_generator
            if settings.fake_providers
            else ChatReviewGenerator(chat_provider(settings))
        ),
        profile_reader=student_profile_reader,
    )
    exercise_generator = (
        DeterministicExerciseGenerator()
        if settings.fake_providers
        else ChatExerciseGenerator(chat_provider(settings))
    )
    exercise_store = SqlExerciseSetStore()
    wrong_book_store = SqlWrongBookStore()

    def teacher_factory(checkpointer: Any) -> Any:
        lesson = build_lesson_plan_graph(
            context_loader=context_loader,
            understanding_graph=understanding,
            research_graph=research,
            lesson_plan_graph=teacher_lesson,
        )
        return build_teacher_parent_graph(
            lesson_plan_graph=lesson,
            teacher_exercise_graph=build_teacher_exercise_graph(
                context_loader=context_loader,
                question_generator=exercise_generator,
                exercise_store=exercise_store,
            ),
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
            teacher_homework_graph=build_teacher_homework_graph(
                exercise_store, wrong_book_store.save
            ),
            self_exercise_graph=build_self_exercise_graph(
                context_loader=context_loader,
                question_generator=exercise_generator,
                exercise_store=exercise_store,
                wrong_question_saver=wrong_book_store.save,
            ),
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
    return PostgresWorkflowRunner(url, _workflow_runtime(), setup_on_open=False)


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
    """输入任务、delivery 或恢复事件，输出公开结果；下一跳写任务状态和进度。"""

    # advisory lock 串行化同一任务；resume_event_id 去重，避免重复消费恢复事件。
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
            if task.deleted_at is not None:
                # A soft-deleted task is terminal from the worker's perspective.
                # Acknowledging the stale message prevents an endless redelivery loop.
                return {"status": "deleted"}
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
            emit_workflow_event(
                "workflow.delivery.started",
                task_id=task_id,
                details={
                    "delivery_id": str(persisted_delivery_id),
                    "task_type": task.task_type or "unknown",
                    "role": owner.role.value,
                    "mode": "resume" if resume is not None else "invoke",
                },
            )
            await append_progress(
                session,
                task_id=task_id,
                kind="running",
                data={"status": "running", "delivery_id": str(delivery_id)},
            )
            try:
                if resume is None:
                    # 首次/人工复核输入任务快照，输出完整图结果；
                    # 下一跳统一投影公开状态。
                    task_input = dict(task.input_snapshot)
                    if manual_review is not None:
                        previous = await session.scalar(
                            select(TaskDelivery)
                            .where(
                                TaskDelivery.task_id == task_id,
                                TaskDelivery.status == "completed",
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
                        failed_draft = (
                            diagnostics.get("draft_content")
                            if isinstance(diagnostics, dict)
                            and isinstance(diagnostics.get("draft_content"), dict)
                            else None
                        )
                        emit_workflow_event(
                            "teacher.manual_review.context_prepared",
                            task_id=task_id,
                            details={
                                "quality_issues": quality_feedback,
                                "has_previous_draft": failed_draft is not None,
                                "has_manual_feedback": bool(manual_review.feedback),
                            },
                        )
                        task_input.update(
                            {
                                "manual_review_feedback": manual_review.feedback,
                                "quality_attempts": 0,
                                "quality_issues": [],
                                "attention_summary": None,
                                "quality_feedback": quality_feedback,
                                "draft_content": failed_draft,
                            }
                        )
                    memory_snapshot: dict[str, object] | None = None
                    retrieved_episodes: list[dict[str, object]] = []
                    settings = get_settings()
                    architecture_version = task_input.get(
                        "workflow_architecture_version"
                    )
                    if (
                        settings.memory_enabled
                        and architecture_version == 2
                        and manual_review is None
                    ):
                        scope = AuthenticatedMemoryScopeFactory().from_user(
                            owner, untrusted=None
                        )
                        backend = build_memory_backend(settings)
                        async with backend.open(setup=False) as opened:
                            semantic = SemanticMemory(opened.store)
                            snapshot = await semantic.load_task_snapshot(
                                scope=scope,
                                task_type=task.task_type or "",
                            )
                            memory_snapshot = snapshot.model_dump(mode="json")
                            if settings.memory_episode_retrieval_enabled:
                                query_text = str(
                                    task_input.get("learning_goal")
                                    or task_input.get("topic")
                                    or ""
                                )
                                episodes = await EpisodicMemory(opened.store).search(
                                    EpisodeQuery(
                                        scope=scope,
                                        task_type=task.task_type or "",
                                        text=query_text,
                                        limit=settings.memory_episode_top_k,
                                        relevance_threshold=(
                                            settings.memory_episode_relevance_threshold
                                        ),
                                    )
                                )
                                retrieved_episodes = [
                                    item.model_dump(mode="json") for item in episodes
                                ]
                    emit_workflow_event(
                        "workflow.graph.invoke",
                        task_id=task_id,
                        details={
                            "task_type": task.task_type or "unknown",
                            "architecture_version": architecture_version,
                            "memory_snapshot": memory_snapshot is not None,
                            "retrieved_episode_count": len(retrieved_episodes),
                        },
                    )
                    raw_result = await run_workflow_delivery(
                        runner,
                        profile=_profile(owner),
                        task_input=task_input,
                        thread_id=task.thread_id,
                        branch_id=(
                            str(task.active_branch_id)
                            if task.active_branch_id is not None
                            else None
                        ),
                        semantic_snapshot=memory_snapshot,
                        retrieved_episodes=retrieved_episodes,
                    )
                    encoded = jsonable_encoder(raw_result)
                else:
                    # 恢复输入持久化信封，按任务原架构适配 payload；
                    # 下一跳从中断节点继续。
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
                        emit_workflow_event(
                            "workflow.graph.resume",
                            task_id=task_id,
                            details={
                                "resume_kind": resume.kind,
                                "architecture_version": architecture_version,
                            },
                        )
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
                    # 对内部 delivery 结果保留 legacy 可读投影，
                    # runner 已实际消费 V2 payload。
                    result["resume_payload"] = resume.workflow_payload()
                if resume is None:
                    if not isinstance(encoded, dict):
                        raise RuntimeError("workflow_result_invalid")
                    result = dict(encoded)
            except Exception as error:
                emit_workflow_event(
                    "workflow.delivery.failed",
                    task_id=task_id,
                    details={
                        "delivery_id": str(persisted_delivery_id),
                        "error_type": error.__class__.__name__,
                        "error": str(error)[:500],
                    },
                    level=logging.ERROR,
                )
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
            # 图结果只允许映射到公开任务状态；输出写入 Task、Delivery 和 SSE 进度。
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
            version_type = None
            if isinstance(completed_version_id, str):
                version_type = await session.scalar(
                    select(ContentVersion.content_type).where(
                        ContentVersion.id == UUID(completed_version_id)
                    )
                )
            if (
                public_status == "completed"
                and isinstance(completed_version_id, str)
                and version_type
                in {
                    ContentType.STUDENT_REVIEW,
                    ContentType.TEACHER_MATERIAL,
                }
            ):
                await ArtifactService(
                    SqlAlchemyArtifactRepository(session),
                    object_storage(get_settings()),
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
            if (
                get_settings().memory_enabled
                and public_status in {"completed", "failed", "needs_attention"}
                and task.active_branch_id is not None
            ):
                session.add(
                    MemoryWorkOutbox(
                        kind="episode_project",
                        task_id=task.id,
                        branch_id=task.active_branch_id,
                        user_id=task.owner_id,
                        dedupe_key=(
                            f"episode:{task.id}:{task.active_branch_id}:"
                            f"{delivery.delivery_id}"
                        ),
                        status="pending",
                    )
                )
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
            emit_workflow_event(
                "workflow.delivery.completed",
                task_id=task_id,
                details={
                    "delivery_id": str(persisted_delivery_id),
                    "task_type": task.task_type or "unknown",
                    "status": public_status,
                    "waiting_reason": progress_data.get("waiting_reason"),
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                },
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
