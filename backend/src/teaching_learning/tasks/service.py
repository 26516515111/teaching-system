"""Transactional task creation and owner-scoped queries."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentType, ContentVersion
from teaching_learning.artifacts.service import SqlAlchemyArtifactRepository
from teaching_learning.assessments.models import (
    AssessmentAttempt,
    Exercise,
    Task,
    Weakness,
)
from teaching_learning.courses.models import Course, CourseMembership, MembershipStatus
from teaching_learning.identity.models import User, UserRole
from teaching_learning.tasks.models import (
    ManualReviewResumeOutbox,
    TaskDelivery,
    TaskDispatchOutbox,
    TaskProgressEvent,
    WrongBookSelectionOutbox,
)
from teaching_learning.tasks.schemas import (
    ContentVersionResult,
    ScoreResult,
    TaskActionContext,
    TaskAttentionDetail,
    TaskResponse,
    TaskResult,
    TaskTypeValue,
    WaitingReason,
    WeaknessResult,
)
from teaching_learning.workflows.content_models import VersionedContent


class TaskNotFoundError(LookupError):
    pass


class InvalidRoleTaskError(ValueError):
    pass


class ManualReviewStateError(ValueError):
    pass


class ManualReviewConflictError(ValueError):
    pass


class WrongBookSelectionStateError(ValueError):
    pass


class WrongBookSelectionConflictError(ValueError):
    pass


@dataclass(frozen=True)
class ManualReviewResumeResult:
    outbox: ManualReviewResumeOutbox
    created: bool


@dataclass(frozen=True)
class WrongBookSelectionResult:
    outbox: WrongBookSelectionOutbox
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
    if not isinstance(result, dict):
        return None, None
    raw_reason = result.get("waiting_reason")
    if raw_reason not in _WAITING_REASONS:
        return None, None
    reason = cast(WaitingReason, raw_reason)
    raw_context = result.get("action_context")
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
            **input_snapshot,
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


async def get_owned_task(session: AsyncSession, owner: User, task_id: UUID) -> Task:
    task = await session.scalar(
        select(Task).where(
            Task.id == task_id,
            Task.owner_id == owner.id,
            Task.owner_role == owner.role,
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
    if latest_attempt is not None:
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
            attention = TaskAttentionDetail(
                stage="草稿质量检查",
                llm_invoked=True,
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
            ),
            "attention": attention,
        }
    )


async def list_owned_tasks(session: AsyncSession, owner: User) -> list[TaskResponse]:
    tasks = list(
        await session.scalars(
            select(Task)
            .where(Task.owner_id == owner.id, Task.owner_role == owner.role)
            .order_by(Task.created_at, Task.id)
        )
    )
    deliveries = await _latest_deliveries(session, [task.id for task in tasks])
    responses = []
    for task in tasks:
        waiting_reason, action_context = _waiting_action(task, deliveries.get(task.id))
        responses.append(
            TaskResponse.model_validate(task).model_copy(
                update={
                    "waiting_reason": waiting_reason,
                    "action_context": action_context,
                }
            )
        )
    return responses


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
