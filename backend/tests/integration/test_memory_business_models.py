from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentVersion  # noqa: F401
from teaching_learning.assessments.models import Task
from teaching_learning.courses.models import Course  # noqa: F401
from teaching_learning.identity.models import User, UserRole
from teaching_learning.memory.models import MemoryWorkOutbox, TaskBranch, TaskFeedback
from teaching_learning.memory.outbox import claim_ready_memory_work


async def _user(session: AsyncSession) -> User:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"memory_{uuid4().hex[:16]}",
        password_digest="digest",
        role=UserRole.STUDENT,
        display_name="Memory User",
    )
    session.add(user)
    await session.flush()
    return user


async def _task_with_branch(
    session: AsyncSession, user: User
) -> tuple[Task, TaskBranch]:
    task = Task(
        student_id=user.id,
        owner_id=user.id,
        owner_role=UserRole.STUDENT,
        status="completed",
        task_type="student_review",
        thread_id=f"memory-task-{uuid4().hex}",
    )
    session.add(task)
    await session.flush()
    branch = TaskBranch(
        task_id=task.id,
        branch_no=1,
        reason="initial",
        status="completed",
        runtime_revision="workflow-v2",
        created_by_id=user.id,
    )
    session.add(branch)
    await session.flush()
    task.active_branch_id = branch.id
    await session.flush()
    return task, branch


@pytest.mark.asyncio
async def test_business_facts_reject_cross_task_branch_reference(
    db_session: AsyncSession,
) -> None:
    user = await _user(db_session)
    task_one, branch_one = await _task_with_branch(db_session, user)
    task_two, branch_two = await _task_with_branch(db_session, user)

    db_session.add(
        TaskFeedback(
            task_id=task_one.id,
            branch_id=branch_two.id,
            actor_id=user.id,
            rating="positive",
            target_kind="task_result",
            target_ref="delivery",
            result_fingerprint="a" * 64,
            idempotency_key="cross-task",
            request_hash="b" * 64,
            episode_id=uuid4(),
            profile_update_status="pending",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
    assert task_one.id != task_two.id
    assert branch_one.task_id == task_one.id


@pytest.mark.asyncio
async def test_memory_outbox_dependency_blocks_then_releases(
    db_session: AsyncSession,
) -> None:
    dependency = MemoryWorkOutbox(
        kind="episode_project", dedupe_key=f"episode:{uuid4()}"
    )
    db_session.add(dependency)
    await db_session.flush()
    dependent = MemoryWorkOutbox(
        kind="profile_consolidate",
        dedupe_key=f"profile:{uuid4()}",
        depends_on_id=dependency.id,
        status="blocked",
    )
    db_session.add(dependent)
    await db_session.flush()

    ready = await claim_ready_memory_work(db_session)
    assert dependency.id in [row.id for row in ready]
    assert dependent.id not in [row.id for row in ready]

    dependency.status = "completed"
    await db_session.flush()
    ready = await claim_ready_memory_work(db_session)
    assert dependent.id in [row.id for row in ready]
