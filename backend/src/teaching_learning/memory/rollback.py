"""Validated checkpoint fork primitives."""

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import Task
from teaching_learning.identity.models import User
from teaching_learning.memory.history import CheckpointHistoryReader
from teaching_learning.memory.models import (
    MemoryWorkOutbox,
    TaskBranch,
    TaskRollbackRequest,
)
from teaching_learning.memory.schemas import RollbackRequestBody
from teaching_learning.tasks.service import TaskNotFoundError, get_owned_task

ROLLBACK_PATCH_FIELDS = frozenset({"manual_review_feedback"})


class RollbackRejectedError(ValueError):
    pass


def validate_rollback_patch(input_patch: dict[str, object]) -> dict[str, object]:
    if set(input_patch) - ROLLBACK_PATCH_FIELDS:
        raise RollbackRejectedError("rollback_patch_not_allowed")
    return dict(input_patch)


@dataclass(frozen=True)
class RollbackFork:
    branch_id: str
    input_patch: dict[str, object]


class RollbackCoordinator:
    def __init__(self, history: CheckpointHistoryReader) -> None:
        self._history = history

    async def request_from_api(
        self,
        *,
        session: AsyncSession,
        user: User,
        task_id: UUID,
        request: RollbackRequestBody,
        idempotency_key: str,
    ) -> TaskRollbackRequest:
        try:
            task = await get_owned_task(session, user, task_id)
        except TaskNotFoundError:
            raise
        if task.thread_id is None or task.active_branch_id is None:
            raise RollbackRejectedError("task_branch_missing")
        if request.checkpoint_ns:
            raise RollbackRejectedError("checkpoint_not_root")
        patch = validate_rollback_patch(dict(request.input_patch))
        canonical = json.dumps(
            request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        request_hash = hashlib.sha256(canonical.encode()).hexdigest()
        existing = await session.scalar(
            select(TaskRollbackRequest).where(
                TaskRollbackRequest.task_id == task.id,
                TaskRollbackRequest.actor_id == user.id,
                TaskRollbackRequest.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise RollbackRejectedError("idempotency_key_reused")
            return existing
        restorability = await self._history.check_restorability(
            thread_id=task.thread_id, checkpoint_id=request.checkpoint_id
        )
        if not restorability.restorable:
            raise RollbackRejectedError(
                restorability.reason or "checkpoint_not_restorable"
            )
        locked_task = await session.scalar(
            select(Task).where(Task.id == task.id).with_for_update()
        )
        assert locked_task is not None and locked_task.active_branch_id is not None
        task = locked_task
        branch_no = (
            await session.scalar(
                select(func.max(TaskBranch.branch_no)).where(
                    TaskBranch.task_id == task.id
                )
            )
            or 0
        ) + 1
        new_branch = TaskBranch(
            task_id=task.id,
            branch_no=branch_no,
            parent_branch_id=task.active_branch_id,
            reason="rollback",
            status="active",
            fork_checkpoint_ns=request.checkpoint_ns,
            fork_checkpoint_id=request.checkpoint_id,
            runtime_revision="workflow-v2",
            created_by_id=user.id,
        )
        session.add(new_branch)
        await session.flush()
        rollback = TaskRollbackRequest(
            task_id=task.id,
            actor_id=user.id,
            source_branch_id=task.active_branch_id,
            new_branch_id=new_branch.id,
            target_thread_id=task.thread_id,
            target_checkpoint_ns=request.checkpoint_ns,
            target_checkpoint_id=request.checkpoint_id,
            mode=request.mode,
            input_patch=patch,
            reason=request.reason,
            runtime_revision="workflow-v2",
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            status="pending",
        )
        session.add(rollback)
        await session.flush()
        session.add(
            MemoryWorkOutbox(
                kind="checkpoint_rollback",
                task_id=task.id,
                branch_id=new_branch.id,
                user_id=user.id,
                rollback_request_id=rollback.id,
                dedupe_key=f"rollback:{rollback.id}",
                status="pending",
            )
        )
        task.active_branch_id = new_branch.id
        await session.commit()
        await session.refresh(rollback)
        return rollback


async def fork_checkpoint(
    graph: object,
    *,
    thread_id: str,
    checkpoint_ns: str,
    checkpoint_id: str,
    branch_id: str,
    input_patch: dict[str, object],
    as_node: str | None = None,
) -> object:
    patch = validate_rollback_patch(input_patch)
    target = {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": checkpoint_ns,
            "checkpoint_id": checkpoint_id,
        }
    }
    update = {"branch_id": branch_id, **patch}
    # Let LangGraph infer the source node from the checkpoint. ``__start__``
    # is not a workflow node and makes rollback graph-dependent.
    fork_config = await graph.aupdate_state(target, update, as_node=as_node)  # type: ignore[attr-defined]
    return await graph.ainvoke(None, config=fork_config)  # type: ignore[attr-defined]
