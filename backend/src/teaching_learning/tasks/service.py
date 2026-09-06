"""Transactional task creation and owner-scoped queries."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentType, ContentVersion
from teaching_learning.artifacts.service import SqlAlchemyArtifactRepository
from teaching_learning.assessments.models import (
    Answer,
    AssessmentAttempt,
    Exercise,
    Task,
    Weakness,
)
from teaching_learning.courses.models import Course, CourseMembership, MembershipStatus
from teaching_learning.db import utc_now
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.models import Document, DocumentState
from teaching_learning.memory.episode_projection import episode_id
from teaching_learning.memory.models import MemoryWorkOutbox, TaskBranch, TaskFeedback
from teaching_learning.tasks.models import (
    ManualReviewResumeOutbox,
    TaskDelivery,
    TaskDispatchOutbox,
    TaskProgressEvent,
    WrongBookSelectionOutbox,
)
from teaching_learning.tasks.schemas import (
    AnswerReview,
    ContentVersionResult,
    ScoreResult,
    TaskActionContext,
    TaskAttentionDetail,
    TaskDeletionResponse,
    TaskResponse,
    TaskResult,
    TaskTypeValue,
    WaitingReason,
    WeaknessResult,
)
from teaching_learning.workflows.content_models import VersionedContent
from teaching_learning.workflows.teacher.plan_session import PlanAgentSessionInitializer


class TaskNotFoundError(LookupError):
    pass


class InvalidRoleTaskError(ValueError):
    pass


class TaskRetryStateError(ValueError):
    pass


class ManualReviewStateError(ValueError):
    pass


class ManualReviewConflictError(ValueError):
    pass


class WrongBookSelectionStateError(ValueError):
    pass


class WrongBookSelectionConflictError(ValueError):
    pass


class TaskDeletionStateError(ValueError):
    pass


class ExercisePublicationStateError(ValueError):
    pass


class TaskFeedbackStateError(ValueError):
    pass


class TaskFeedbackConflictError(ValueError):
    pass


async def create_task_feedback(
    session: AsyncSession,
    user: User,
    *,
    task_id: UUID,
    rating: str,
    idempotency_key: str,
) -> TaskFeedback:
    task = await session.scalar(
        select(Task)
        .where(Task.id == task_id, Task.owner_id == user.id, Task.deleted_at.is_(None))
        .with_for_update()
    )
    if task is None:
        raise TaskNotFoundError("task_not_found")
    if task.status != "completed" or task.active_branch_id is None:
        raise TaskFeedbackStateError("task_feedback_requires_completed_task")
    canonical = json.dumps({"rating": rating}, sort_keys=True, separators=(",", ":"))
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    existing = await session.scalar(
        select(TaskFeedback).where(
            TaskFeedback.actor_id == user.id,
            TaskFeedback.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise TaskFeedbackConflictError("idempotency_key_reused")
        return existing
    delivery = await session.scalar(
        select(TaskDelivery)
        .where(TaskDelivery.task_id == task.id, TaskDelivery.status == "completed")
        .order_by(TaskDelivery.completed_at.desc(), TaskDelivery.delivery_id.desc())
        .limit(1)
    )
    if delivery is None or delivery.result is None:
        raise TaskFeedbackStateError("task_result_not_found")
    encoded_result = json.dumps(delivery.result, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(encoded_result.encode()).hexdigest()
    existing_target = await session.scalar(
        select(TaskFeedback).where(
            TaskFeedback.task_id == task.id,
            TaskFeedback.branch_id == task.active_branch_id,
            TaskFeedback.actor_id == user.id,
            TaskFeedback.target_kind == "task_result",
            TaskFeedback.result_fingerprint == fingerprint,
        )
    )
    if existing_target is not None:
        if existing_target.rating != rating:
            raise TaskFeedbackConflictError("task_feedback_already_recorded")
        return existing_target
    feedback = TaskFeedback(
        task_id=task.id,
        branch_id=task.active_branch_id,
        actor_id=user.id,
        rating=rating,
        target_kind="task_result",
        target_ref=str(delivery.delivery_id),
        result_fingerprint=fingerprint,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        episode_id=episode_id(task.id, task.active_branch_id),
        profile_update_status="pending" if rating == "positive" else "not_requested",
    )
    session.add(feedback)
    await session.flush()
    episode_work = MemoryWorkOutbox(
        kind="episode_project",
        task_id=task.id,
        branch_id=task.active_branch_id,
        feedback_id=feedback.id,
        user_id=user.id,
        dedupe_key=f"episode:{task.id}:{task.active_branch_id}:{feedback.id}",
        status="pending",
    )
    session.add(episode_work)
    await session.flush()
    if rating == "positive":
        session.add(
            MemoryWorkOutbox(
                kind="profile_consolidate",
                task_id=task.id,
                branch_id=task.active_branch_id,
                feedback_id=feedback.id,
                user_id=user.id,
                depends_on_id=episode_work.id,
                dedupe_key=f"profile:{feedback.id}:v1",
                status="blocked",
            )
        )
    await session.commit()
    await session.refresh(feedback)
    return feedback


@dataclass(frozen=True)
class ManualReviewResumeResult:
    outbox: ManualReviewResumeOutbox
    created: bool


@dataclass(frozen=True)
class WrongBookSelectionResult:
    outbox: WrongBookSelectionOutbox
    created: bool


@dataclass(frozen=True)
class ExercisePublicationResult:
    task: Task
    student_task_ids: list[UUID]
    published_at: datetime
    created: bool


_WAITING_REASONS = {
    "answer_required",
    "homework_attempt_required",
    "self_exercise_attempt_required",
    "approval_required",
    "review_approval_required",
    "teacher_confirmation_required",
    "wrong_book_selection_required",
}


def _waiting_action(
    task: Task, delivery: TaskDelivery | None
) -> tuple[WaitingReason | None, TaskActionContext | None]:
    """从最新 delivery 提取前端可用的等待能力，不暴露 checkpoint 内部状态。"""

    if task.status not in {"waiting_answer", "waiting_approval"}:
        return None, None
    result = delivery.result if delivery is not None else None
    raw_reason = result.get("waiting_reason") if isinstance(result, dict) else None
    # 迁移前 delivery 没有 waiting_reason；只对语义唯一的任务类型做兼容推断。
    if raw_reason not in _WAITING_REASONS:
        fallback_reasons: dict[tuple[str, str | None], str] = {
            ("waiting_approval", "teacher_prep"): "approval_required",
            ("waiting_approval", "lesson_plan"): "approval_required",
            (
                "waiting_approval",
                "teacher_exercise",
            ): "teacher_confirmation_required",
            ("waiting_approval", "student_review"): "review_approval_required",
            ("waiting_approval", "review_material"): "review_approval_required",
            ("waiting_answer", "teacher_homework"): "homework_attempt_required",
            ("waiting_answer", "self_exercise"): "self_exercise_attempt_required",
        }
        raw_reason = fallback_reasons.get((task.status, task.task_type))
    if raw_reason not in _WAITING_REASONS:
        return None, None
    reason = cast(WaitingReason, raw_reason)
    raw_context = result.get("action_context") if isinstance(result, dict) else None
    context = None
    if reason == "wrong_book_selection_required" and isinstance(raw_context, dict):
        try:
            context = TaskActionContext.model_validate(raw_context)
        except ValueError:
            context = None
    return reason, context


async def _latest_deliveries(
    session: AsyncSession, task_ids: list[UUID]
) -> dict[UUID, TaskDelivery]:
    if not task_ids:
        return {}
    deliveries = list(
        await session.scalars(
            select(TaskDelivery)
            .where(
                TaskDelivery.task_id.in_(task_ids),
                TaskDelivery.status == "completed",
            )
            .distinct(TaskDelivery.task_id)
            .order_by(
                TaskDelivery.task_id,
                TaskDelivery.completed_at.desc(),
                TaskDelivery.delivery_id.desc(),
            )
        )
    )
    return {delivery.task_id: delivery for delivery in deliveries}


def _allowed_task_types(role: UserRole) -> set[TaskTypeValue]:
    if role is UserRole.STUDENT:
        return {
            "student_review",
            "review_material",
            "teacher_homework",
            "self_exercise",
        }
    return {"teacher_prep", "lesson_plan", "teacher_exercise"}


async def _is_course_actor(session: AsyncSession, user: User, course_id: UUID) -> bool:
    if user.role is UserRole.TEACHER:
        return (
            await session.scalar(
                select(Course.id).where(
                    Course.id == course_id, Course.teacher_id == user.id
                )
            )
            is not None
        )
    return (
        await session.scalar(
            select(CourseMembership.id).where(
                CourseMembership.course_id == course_id,
                CourseMembership.student_id == user.id,
                CourseMembership.status == MembershipStatus.ACTIVE,
            )
        )
        is not None
    )


async def create_task(
    session: AsyncSession,
    owner: User,
    *,
    course_id: UUID | None,
    task_type: TaskTypeValue,
    input_snapshot: dict[str, object],
    bypass_course_check: bool = False,
) -> Task:
    """Persist a queued task, first progress event, and dispatch in one commit."""

    # 创建 Task、初始进度事件和 dispatch outbox 必须在同一事务中提交，
    # 保证“数据库有任务但没有工作流 delivery”的状态不会出现。
    if task_type not in _allowed_task_types(owner.role):
        raise InvalidRoleTaskError("invalid_role_task")
    if not bypass_course_check:
        if course_id is None or not await _is_course_actor(session, owner, course_id):
            raise TaskNotFoundError("course_not_found")
    normalized_input = dict(input_snapshot)
    if (
        task_type in {"lesson_plan", "teacher_prep", "teacher_exercise"}
        and course_id is not None
    ):
        raw_scope = normalized_input.get("knowledge_scope")
        if not isinstance(raw_scope, dict):
            legacy_ids = normalized_input.get("material_ids")
            selected = legacy_ids if isinstance(legacy_ids, list) else []
            raw_scope = {
                "mode": "selected_documents" if selected else "all_documents",
                "selected_document_ids": selected,
            }
            normalized_input["knowledge_scope"] = raw_scope
        raw_ids = raw_scope.get("selected_document_ids", [])
        selected_ids = (
            [UUID(str(item)) for item in raw_ids] if isinstance(raw_ids, list) else []
        )
        if raw_scope.get("mode") == "selected_documents":
            rows = list(
                await session.scalars(
                    select(Document.id).where(
                        Document.id.in_(selected_ids),
                        Document.course_id == course_id,
                        Document.state == DocumentState.READY,
                    )
                )
            )
            if len(rows) != len(set(selected_ids)):
                raise TaskNotFoundError("selected_document_not_found")
    if task_type in {"lesson_plan", "teacher_prep"}:
        normalized_input.setdefault("plan_prompt", normalized_input.get("topic", ""))
        normalized_input.setdefault(
            "generation_options", {"length": "standard", "style": "lecture"}
        )
        normalized_input["session_seed"] = (
            PlanAgentSessionInitializer()
            .initialize(normalized_input)
            .model_dump(mode="json")
        )
    task_id = uuid4()
    thread_id = f"task-{task_id}"
    task = Task(
        id=task_id,
        student_id=owner.id if owner.role is UserRole.STUDENT else None,
        course_id=course_id,
        owner_id=owner.id,
        owner_role=owner.role,
        version_id=None,
        status="queued",
        task_type=task_type,
        thread_id=thread_id,
        input_snapshot={
            **normalized_input,
            "task_type": task_type,
            "task_id": str(task_id),
            "thread_id": thread_id,
            "course_id": str(course_id) if course_id is not None else None,
            "actor_id": str(owner.id),
            "actor_role": owner.role.value,
            "version_id": None,
            "workflow_architecture_version": 2,
        },
        error=None,
    )
    session.add(task)
    await session.flush()
    branch = TaskBranch(
        task_id=task.id,
        branch_no=1,
        parent_branch_id=None,
        reason="initial",
        status="active",
        runtime_revision="workflow-v2",
        created_by_id=owner.id,
    )
    session.add(branch)
    await session.flush()
    task.active_branch_id = branch.id
    session.add(TaskDispatchOutbox(task_id=task_id, status="pending"))
    session.add(
        TaskProgressEvent(
            task_id=task_id,
            event_id=1,
            kind="queued",
            data={"status": "queued"},
        )
    )
    await session.commit()
    await session.refresh(task)
    return task


async def retry_failed_task(
    session: AsyncSession, owner: User, *, task_id: UUID
) -> Task:
    """Requeue a failed task on its existing thread for checkpoint reload."""
    task = await session.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.owner_id == owner.id,
            Task.deleted_at.is_(None),
        ).with_for_update()
    )
    if task is None:
        raise TaskNotFoundError("task_not_found")
    if task.status != "failed" or task.thread_id is None:
        raise TaskRetryStateError("task_retry_requires_failed_task")
    outbox = await session.scalar(
        select(TaskDispatchOutbox)
        .where(TaskDispatchOutbox.task_id == task.id)
        .with_for_update()
    )
    if outbox is None:
        raise TaskRetryStateError("task_dispatch_missing")
    outbox.status = "pending"
    outbox.delivery_id = uuid4()
    outbox.attempts = 0
    outbox.last_error = None
    outbox.published_at = None
    task.status = "queued"
    task.error = None
    next_event_id = (await session.scalar(
        select(func.max(TaskProgressEvent.event_id)).where(
            TaskProgressEvent.task_id == task.id
        )
    ) or 0) + 1
    session.add(TaskProgressEvent(
        task_id=task.id,
        event_id=next_event_id,
        kind="queued",
        data={
            "status": "queued",
            "reason": "retry_from_checkpoint",
            "thread_id": task.thread_id,
        },
    ))
    await session.commit()
    await session.refresh(task)
    return task


async def publish_teacher_exercise(
    session: AsyncSession,
    teacher: User,
    *,
    task_id: UUID,
) -> ExercisePublicationResult:
    """Publish one generated set and atomically assign it to active students."""

    source = await session.scalar(
        select(Task)
        .where(
            Task.id == task_id,
            Task.owner_id == teacher.id,
            Task.owner_role == UserRole.TEACHER,
            Task.task_type == "teacher_exercise",
            Task.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if source is None:
        raise TaskNotFoundError("task_not_found")
    if source.course_id is None or source.version_id is None:
        raise ExercisePublicationStateError("exercise_not_ready")

    snapshot = dict(source.input_snapshot or {})
    raw_published_at = snapshot.get("published_at")
    if isinstance(raw_published_at, str):
        assigned = list(
            await session.scalars(
                select(Task.id).where(
                    Task.task_type == "teacher_homework",
                    Task.course_id == source.course_id,
                    Task.input_snapshot.contains({"homework_id": str(source.id)}),
                )
            )
        )
        return ExercisePublicationResult(
            task=source,
            student_task_ids=assigned,
            published_at=datetime.fromisoformat(raw_published_at),
            created=False,
        )
    if source.status not in {"waiting_approval", "completed"}:
        raise ExercisePublicationStateError("exercise_not_waiting_publication")

    version_type = await session.scalar(
        select(ContentVersion.content_type).where(
            ContentVersion.id == source.version_id,
            ContentVersion.task_id == source.id,
        )
    )
    question_count = await session.scalar(
        select(func.count(Exercise.id)).where(
            Exercise.task_id == source.id,
            Exercise.version_id == source.version_id,
        )
    )
    if version_type is not ContentType.EXERCISE_SET or not question_count:
        raise ExercisePublicationStateError("exercise_not_ready")

    student_ids = list(
        await session.scalars(
            select(CourseMembership.student_id).where(
                CourseMembership.course_id == source.course_id,
                CourseMembership.status == MembershipStatus.ACTIVE,
            )
        )
    )
    existing_tasks = (
        list(
            await session.scalars(
                select(Task).where(
                    Task.task_type == "teacher_homework",
                    Task.course_id == source.course_id,
                    Task.owner_id.in_(student_ids),
                    Task.input_snapshot.contains({"homework_id": str(source.id)}),
                )
            )
        )
        if student_ids
        else []
    )
    assigned_by_student = {task.owner_id: task.id for task in existing_tasks}

    for student_id in student_ids:
        if student_id in assigned_by_student:
            continue
        student_task_id = uuid4()
        thread_id = f"task-{student_task_id}"
        student_task = Task(
            id=student_task_id,
            student_id=student_id,
            course_id=source.course_id,
            owner_id=student_id,
            owner_role=UserRole.STUDENT,
            version_id=None,
            status="queued",
            task_type="teacher_homework",
            thread_id=thread_id,
            input_snapshot={
                "homework_id": str(source.id),
                "task_type": "teacher_homework",
                "task_id": str(student_task_id),
                "thread_id": thread_id,
                "course_id": str(source.course_id),
                "actor_id": str(student_id),
                "actor_role": UserRole.STUDENT.value,
                "version_id": None,
                "workflow_architecture_version": 2,
            },
            error=None,
        )
        session.add(student_task)
        session.add(TaskDispatchOutbox(task_id=student_task_id, status="pending"))
        session.add(
            TaskProgressEvent(
                task_id=student_task_id,
                event_id=1,
                kind="queued",
                data={"status": "queued", "reason": "teacher_publication"},
            )
        )
        assigned_by_student[student_id] = student_task_id

    published_at = utc_now()
    source.input_snapshot = {**snapshot, "published_at": published_at.isoformat()}
    source.status = "completed"
    source.error = None
    next_event_id = (
        await session.scalar(
            select(func.max(TaskProgressEvent.event_id)).where(
                TaskProgressEvent.task_id == source.id
            )
        )
        or 0
    ) + 1
    session.add(
        TaskProgressEvent(
            task_id=source.id,
            event_id=next_event_id,
            kind="completed",
            data={
                "status": "completed",
                "reason": "teacher_publication",
                "assigned_count": len(assigned_by_student),
            },
        )
    )
    try:
        await session.commit()
        await session.refresh(source)
    except Exception:
        await session.rollback()
        raise
    return ExercisePublicationResult(
        task=source,
        student_task_ids=list(assigned_by_student.values()),
        published_at=published_at,
        created=True,
    )


async def get_owned_task(session: AsyncSession, owner: User, task_id: UUID) -> Task:
    task = await session.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.owner_id == owner.id,
            Task.owner_role == owner.role,
            Task.deleted_at.is_(None),
        )
    )
    if task is None:
        raise TaskNotFoundError("task_not_found")
    return task


async def get_owned_task_detail(
    session: AsyncSession, owner: User, task_id: UUID
) -> TaskResponse:
    # 这里把 checkpoint/任务结果、版本、练习评分和已审批制品拼成前端读模型，
    # 不直接暴露 LangGraph 的内部状态结构。
    task = await get_owned_task(session, owner, task_id)
    latest_delivery = (await _latest_deliveries(session, [task.id])).get(task.id)
    exercises = list(
        await session.scalars(
            select(Exercise)
            .where(Exercise.task_id == task.id)
            .order_by(Exercise.created_at, Exercise.id)
        )
    )
    version = None
    artifacts = []
    if task.version_id is not None:
        stored_version = await session.scalar(
            select(ContentVersion).where(
                ContentVersion.id == task.version_id,
                ContentVersion.task_id == task.id,
            )
        )
        # 题目集审计快照包含标准答案/rubric；学生接口只返回脱敏 ExerciseResult。
        if (
            stored_version is not None
            and stored_version.content_type is not ContentType.EXERCISE_SET
        ):
            validated = VersionedContent.model_validate(
                {
                    "content_type": stored_version.content_type,
                    "content": stored_version.content,
                }
            )
            version = ContentVersionResult(
                id=stored_version.id,
                task_id=stored_version.task_id,
                version_number=stored_version.version_number,
                content_type=validated.content_type,
                content=validated.content,
                parent_version_id=stored_version.parent_version_id,
                created_at=stored_version.created_at,
            )
            artifacts = await SqlAlchemyArtifactRepository(
                session
            ).list_downloadable_artifacts(stored_version.id, owner.id)

    latest_attempt = await session.scalar(
        select(AssessmentAttempt)
        .where(AssessmentAttempt.task_id == task.id)
        .order_by(AssessmentAttempt.submitted_at.desc(), AssessmentAttempt.id.desc())
        .limit(1)
    )
    score = None
    answer_reviews: list[AnswerReview] = []
    if latest_attempt is not None:
        answer_rows = await session.execute(
            select(Answer, Exercise)
            .join(Exercise, Exercise.id == Answer.exercise_id)
            .where(Answer.attempt_id == latest_attempt.id)
            .order_by(Exercise.created_at, Exercise.id)
        )
        answer_reviews = [
            AnswerReview(
                exercise_id=exercise.id,
                answer=answer.response,
                score=answer.score,
                possible=answer.possible,
                correct=answer.score == answer.possible,
                reference_answer=exercise.standard_answer,
                reason=answer.reason,
            )
            for answer, exercise in answer_rows
        ]
        weaknesses = list(
            await session.scalars(
                select(Weakness)
                .where(Weakness.attempt_id == latest_attempt.id)
                .order_by(Weakness.knowledge_point, Weakness.id)
            )
        )
        score = ScoreResult(
            total_score=latest_attempt.total_score,
            total_possible=latest_attempt.total_possible,
            error_rate=latest_attempt.error_rate,
            weaknesses=[WeaknessResult.model_validate(item) for item in weaknesses],
        )
    attention = None
    if task.status == "needs_attention":
        diagnostics = latest_delivery.result if latest_delivery is not None else None
        if isinstance(diagnostics, dict):
            raw_draft = diagnostics.get("draft_content")
            draft = None
            if isinstance(raw_draft, dict):
                try:
                    draft = VersionedContent.model_validate(
                        {
                            "content_type": "teacher_material",
                            "content": raw_draft,
                        }
                    ).content
                except ValueError:
                    draft = None
            raw_issues = diagnostics.get("quality_issues", [])
            issues = (
                [item for item in raw_issues if isinstance(item, str)]
                if isinstance(raw_issues, list)
                else []
            )
            attempts = diagnostics.get("quality_attempts", 0)
            # 历史 delivery 没有记录该字段时保留旧版“已调用 LLM”的展示语义。
            llm_invoked = diagnostics.get("llm_invoked", True)
            attention = TaskAttentionDetail(
                stage="草稿质量检查",
                llm_invoked=llm_invoked if isinstance(llm_invoked, bool) else False,
                llm_attempts=attempts if isinstance(attempts, int) else 0,
                quality_issues=issues,
                summary=(
                    diagnostics.get("attention_summary")
                    if isinstance(diagnostics.get("attention_summary"), str)
                    else task.error or "草稿需要人工检查后重新生成。"
                ),
                draft=draft,
            )
    waiting_reason, action_context = _waiting_action(task, latest_delivery)
    return TaskResponse.model_validate(task).model_copy(
        update={
            "waiting_reason": waiting_reason,
            "action_context": action_context,
            "result": TaskResult(
                exercises=exercises,
                version=version,
                score=score,
                artifacts=artifacts,
                answer_reviews=answer_reviews,
            ),
            "attention": attention,
        }
    )


async def list_owned_tasks(session: AsyncSession, owner: User) -> list[TaskResponse]:
    tasks = list(
        await session.scalars(
            select(Task)
            .where(
                Task.owner_id == owner.id,
                Task.owner_role == owner.role,
                Task.deleted_at.is_(None),
            )
            .order_by(Task.created_at, Task.id)
        )
    )
    # 列表读模型也带上最新评分，保证学生提交后首页/课程作业区立即反映成绩。
    return [await get_owned_task_detail(session, owner, task.id) for task in tasks]


def _task_deletion_response(task: Task, *, prior_status: str) -> TaskDeletionResponse:
    if task.deleted_at is None or task.deleted_by_id is None:
        raise RuntimeError("task_deletion_metadata_missing")
    topic = None
    if isinstance(task.input_snapshot, dict):
        raw_topic = task.input_snapshot.get("topic")
        topic = raw_topic if isinstance(raw_topic, str) else None
    return TaskDeletionResponse(
        task_id=task.id,
        course_id=task.course_id,
        task_type=task.task_type,
        topic=topic,
        prior_status=prior_status,
        deleted_at=task.deleted_at,
        deleted_by_id=task.deleted_by_id,
    )


async def delete_owned_preparation_task(
    session: AsyncSession, owner: User, *, task_id: UUID
) -> TaskDeletionResponse:
    """Soft-delete one terminal or draft teacher preparation task under a row lock."""

    task = await session.scalar(
        select(Task)
        .where(
            Task.id == task_id,
            Task.owner_id == owner.id,
            Task.owner_role == UserRole.TEACHER,
            Task.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if task is None:
        raise TaskNotFoundError("task_not_found")
    if task.task_type not in {"teacher_prep", "lesson_plan"}:
        raise TaskDeletionStateError("task_type_not_deletable")
    if task.status not in {"draft", "failed", "completed"}:
        raise TaskDeletionStateError("task_status_not_deletable")
    prior_status = task.status
    task.deleted_at = utc_now()
    task.deleted_by_id = owner.id
    try:
        await session.commit()
        await session.refresh(task)
    except Exception:
        await session.rollback()
        raise
    return _task_deletion_response(task, prior_status=prior_status)


async def list_owned_task_deletions(
    session: AsyncSession, owner: User, *, course_id: UUID
) -> list[TaskDeletionResponse]:
    if owner.role is not UserRole.TEACHER:
        return []
    tasks = list(
        await session.scalars(
            select(Task)
            .where(
                Task.owner_id == owner.id,
                Task.owner_role == UserRole.TEACHER,
                Task.course_id == course_id,
                Task.deleted_at.is_not(None),
                Task.deleted_by_id.is_not(None),
            )
            .order_by(Task.deleted_at.desc(), Task.id.desc())
        )
    )
    return [_task_deletion_response(task, prior_status=task.status) for task in tasks]


def _manual_review_hash(feedback: str) -> str:
    canonical = json.dumps(
        {"feedback": feedback},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


async def request_manual_review_resume(
    session: AsyncSession,
    owner: User,
    *,
    task_id: UUID,
    feedback: str,
    idempotency_key: str,
) -> ManualReviewResumeResult:
    """Queue one idempotent rerun of an owned needs-attention task."""

    # 人工复核只允许 needs_attention 任务重新排队，并用幂等键避免重复恢复图执行。
    request_hash = _manual_review_hash(feedback)
    task = await session.scalar(
        select(Task)
        .where(
            Task.id == task_id,
            Task.owner_id == owner.id,
            Task.owner_role == owner.role,
        )
        .with_for_update()
    )
    if task is None:
        raise TaskNotFoundError("task_not_found")
    existing = await session.scalar(
        select(ManualReviewResumeOutbox).where(
            ManualReviewResumeOutbox.task_id == task_id,
            ManualReviewResumeOutbox.actor_id == owner.id,
            ManualReviewResumeOutbox.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise ManualReviewConflictError("idempotency_key_payload_mismatch")
        return ManualReviewResumeResult(existing, created=False)
    if task.status != "needs_attention":
        raise ManualReviewStateError("task_not_needs_attention")

    outbox = ManualReviewResumeOutbox(
        task_id=task.id,
        actor_id=owner.id,
        feedback=feedback,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        status="pending",
    )
    next_event_id = (
        await session.scalar(
            select(func.max(TaskProgressEvent.event_id)).where(
                TaskProgressEvent.task_id == task.id
            )
        )
        or 0
    ) + 1
    session.add(outbox)
    session.add(
        TaskProgressEvent(
            task_id=task.id,
            event_id=next_event_id,
            kind="queued",
            data={"status": "queued", "reason": "manual_review"},
        )
    )
    task.status = "queued"
    task.error = None
    try:
        await session.commit()
        await session.refresh(outbox)
    except Exception:
        await session.rollback()
        raise
    return ManualReviewResumeResult(outbox, created=True)


async def request_wrong_book_selection(
    session: AsyncSession,
    owner: User,
    *,
    task_id: UUID,
    selection: str,
    requested_ids: list[UUID],
    idempotency_key: str,
) -> WrongBookSelectionResult:
    """校验等待能力并原子创建一次错题选择恢复事件。"""

    # 输入任务读模型中的错题候选和学生决策；输出幂等 outbox；下一跳由 worker 恢复图。
    task = await session.scalar(
        select(Task)
        .where(
            Task.id == task_id,
            Task.owner_id == owner.id,
            Task.owner_role == UserRole.STUDENT,
        )
        .with_for_update()
    )
    if task is None:
        raise TaskNotFoundError("task_not_found")
    if task.version_id is None:
        raise WrongBookSelectionStateError("task_version_required")
    canonical = json.dumps(
        {
            "selection": selection,
            "requested_ids": sorted(str(item) for item in requested_ids),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    existing = await session.scalar(
        select(WrongBookSelectionOutbox).where(
            WrongBookSelectionOutbox.task_id == task.id,
            WrongBookSelectionOutbox.actor_id == owner.id,
            WrongBookSelectionOutbox.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise WrongBookSelectionConflictError("idempotency_key_payload_mismatch")
        return WrongBookSelectionResult(existing, created=False)
    latest_delivery = (await _latest_deliveries(session, [task.id])).get(task.id)
    reason, context = _waiting_action(task, latest_delivery)
    available = context.wrong_question_ids if context is not None else []
    if selection == "all":
        selected = available
    elif selection == "partial":
        selected = list(dict.fromkeys(requested_ids))
    elif selection == "none":
        selected = []
    else:
        raise WrongBookSelectionStateError("invalid_wrong_book_selection")
    if reason != "wrong_book_selection_required" or not available:
        raise WrongBookSelectionStateError("task_not_waiting_wrong_book_selection")
    if not set(selected).issubset(set(available)):
        raise WrongBookSelectionStateError("invalid_wrong_question_selection")
    outbox = WrongBookSelectionOutbox(
        task_id=task.id,
        actor_id=owner.id,
        version_id=task.version_id,
        selected_wrong_question_ids=[str(item) for item in selected],
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        status="pending",
    )
    next_event_id = (
        await session.scalar(
            select(func.max(TaskProgressEvent.event_id)).where(
                TaskProgressEvent.task_id == task.id
            )
        )
        or 0
    ) + 1
    session.add(outbox)
    session.add(
        TaskProgressEvent(
            task_id=task.id,
            event_id=next_event_id,
            kind="queued",
            data={"status": "queued", "reason": "wrong_book_selection"},
        )
    )
    task.status = "queued"
    await session.commit()
    await session.refresh(outbox)
    return WrongBookSelectionResult(outbox, created=True)
