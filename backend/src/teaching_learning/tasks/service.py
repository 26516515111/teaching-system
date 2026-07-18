"""Transactional task creation and owner-scoped queries."""

from __future__ import annotations

from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import Task
from teaching_learning.courses.models import Course, CourseMembership, MembershipStatus
from teaching_learning.identity.models import User, UserRole
from teaching_learning.tasks.models import TaskDispatchOutbox, TaskProgressEvent

TaskType = Literal["student_review", "teacher_prep"]


class TaskNotFoundError(LookupError):
    pass


class InvalidRoleTaskError(ValueError):
    pass


def _expected_task_type(role: UserRole) -> TaskType:
    return "student_review" if role is UserRole.STUDENT else "teacher_prep"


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
    task_type: TaskType,
    input_snapshot: dict[str, object],
    bypass_course_check: bool = False,
) -> Task:
    """Persist a queued task, first progress event, and dispatch in one commit."""

    if task_type != _expected_task_type(owner.role):
        raise InvalidRoleTaskError("invalid_role_task")
    if not bypass_course_check:
        if course_id is None or not await _is_course_actor(session, owner, course_id):
            raise TaskNotFoundError("course_not_found")
    task_id = uuid4()
    task = Task(
        id=task_id,
        student_id=owner.id if owner.role is UserRole.STUDENT else None,
        course_id=course_id,
        owner_id=owner.id,
        owner_role=owner.role,
        version_id=None,
        status="queued",
        task_type=task_type,
        thread_id=f"task-{task_id}",
        input_snapshot={
            **input_snapshot,
            "task_type": task_type,
            "task_id": str(task_id),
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


async def list_owned_tasks(session: AsyncSession, owner: User) -> list[Task]:
    return list(
        await session.scalars(
            select(Task)
            .where(Task.owner_id == owner.id, Task.owner_role == owner.role)
            .order_by(Task.created_at, Task.id)
        )
    )
