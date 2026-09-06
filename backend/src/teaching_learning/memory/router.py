"""Authenticated Agent Memory API routes."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from teaching_learning.config import get_settings
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.memory.backend import OpenedMemoryBackend, build_memory_backend
from teaching_learning.memory.history import CheckpointHistoryReader, ReviewPage
from teaching_learning.memory.rollback import RollbackCoordinator, RollbackRejectedError
from teaching_learning.memory.schemas import (
    ProfileEditRequest,
    ProfileLabel,
    RollbackRequestBody,
    RollbackResponse,
    UserProfileView,
)
from teaching_learning.memory.scope import AuthenticatedMemoryScopeFactory
from teaching_learning.memory.semantic import SemanticMemory
from teaching_learning.tasks.router import IdempotencyKey
from teaching_learning.tasks.service import TaskNotFoundError, get_owned_task

router = APIRouter(prefix="/api/memory", tags=["memory"])


@dataclass(frozen=True)
class MemoryRequestRuntime:
    backend: OpenedMemoryBackend
    semantic: SemanticMemory


async def get_memory_runtime() -> AsyncIterator[MemoryRequestRuntime]:
    settings = get_settings()
    if not settings.memory_enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "agent_memory_disabled"
        )
    backend = build_memory_backend(settings)
    try:
        async with backend.open(setup=False) as opened:
            yield MemoryRequestRuntime(
                backend=opened,
                semantic=SemanticMemory(opened.store),
            )
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "agent_memory_unavailable"
        ) from error


MemoryDependency = Annotated[MemoryRequestRuntime, Depends(get_memory_runtime)]
_scope_factory = AuthenticatedMemoryScopeFactory()


@router.get("/profile", response_model=UserProfileView)
async def get_profile(user: CurrentUser, memory: MemoryDependency) -> object:
    return await memory.semantic.list_profile(
        scope=_scope_factory.from_user(user, untrusted=None)
    )


@router.patch("/profile/{semantic_key}", response_model=ProfileLabel)
async def edit_profile(
    semantic_key: str,
    request: ProfileEditRequest,
    user: CurrentUser,
    _csrf: CsrfToken,
    memory: MemoryDependency,
) -> object:
    try:
        return await memory.semantic.apply_user_edit(
            scope=_scope_factory.from_user(user, untrusted=None),
            semantic_key=semantic_key,
            **request.model_dump(),
        )
    except ValueError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error


@router.delete("/profile/{semantic_key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_profile_label(
    semantic_key: str,
    user: CurrentUser,
    _csrf: CsrfToken,
    memory: MemoryDependency,
) -> Response:
    try:
        await memory.semantic.delete_user_label(
            scope=_scope_factory.from_user(user, untrusted=None),
            semantic_key=semantic_key,
        )
    except ValueError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tasks/{task_id}/history", response_model=ReviewPage)
async def list_task_history(
    task_id: UUID,
    session: DbSession,
    user: CurrentUser,
    memory: MemoryDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before_checkpoint_id: str | None = None,
) -> object:
    try:
        task = await get_owned_task(session, user, task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    if task.thread_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "task_thread_missing")
    return await CheckpointHistoryReader(memory.backend.saver).list_history(
        thread_id=task.thread_id,
        limit=limit,
        before=before_checkpoint_id,
    )


@router.post(
    "/tasks/{task_id}/rollbacks",
    response_model=RollbackResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_task_rollback(
    task_id: UUID,
    request: RollbackRequestBody,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
    memory: MemoryDependency,
) -> object:
    coordinator = RollbackCoordinator(CheckpointHistoryReader(memory.backend.saver))
    try:
        result = await coordinator.request_from_api(
            session=session,
            user=user,
            task_id=task_id,
            request=request,
            idempotency_key=idempotency_key.strip(),
        )
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except RollbackRejectedError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    return RollbackResponse(
        id=result.id,
        task_id=result.task_id,
        new_branch_id=result.new_branch_id,
        status=result.status,
    )
