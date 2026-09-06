"""Owner-scoped task API and durable progress SSE endpoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.providers.chat import ChatResponseError
from teaching_learning.providers.runtime import chat_provider
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.metrics import record_task_dispatch
from teaching_learning.shared.problems import get_request_id
from teaching_learning.tasks.events import iter_progress_events, sse_message
from teaching_learning.tasks.schemas import (
    ExercisePublicationResponse,
    LessonPlanSuggestionRequest,
    LessonPlanSuggestionResponse,
    ManualReviewResumeRequest,
    ManualReviewResumeResponse,
    TaskCreateRequest,
    TaskDeletionResponse,
    TaskFeedbackRequest,
    TaskFeedbackResponse,
    TaskResponse,
    WrongBookSelectionRequest,
    WrongBookSelectionResponse,
)
from teaching_learning.tasks.service import (
    ExercisePublicationStateError,
    InvalidRoleTaskError,
    ManualReviewConflictError,
    ManualReviewStateError,
    TaskDeletionStateError,
    TaskFeedbackConflictError,
    TaskFeedbackStateError,
    TaskNotFoundError,
    TaskRetryStateError,
    WrongBookSelectionConflictError,
    WrongBookSelectionStateError,
    create_task,
    create_task_feedback,
    delete_owned_preparation_task,
    get_owned_task,
    get_owned_task_detail,
    list_owned_task_deletions,
    list_owned_tasks,
    publish_teacher_exercise,
    request_manual_review_resume,
    request_wrong_book_selection,
    retry_failed_task,
)
from teaching_learning.tasks.suggestions import (
    LessonPlanSuggestionMaterialError,
    LessonPlanSuggestionNotFoundError,
    suggest_lesson_plan,
)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128)
]


@router.post(
    "/lesson-plan-suggestion",
    response_model=LessonPlanSuggestionResponse,
)
async def create_lesson_plan_suggestion(
    request: LessonPlanSuggestionRequest,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
) -> object:
    # 输入教师草稿和资料选择，输出可编辑 AI 提示；不会创建任务或修改课程资料。
    provider = chat_provider()
    try:
        result = await suggest_lesson_plan(session, user, request, provider)
    except LessonPlanSuggestionNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except LessonPlanSuggestionMaterialError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error
    except ChatResponseError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    finally:
        close = getattr(provider, "aclose", None)
        if close is not None:
            await close()
    emit_audit_event(
        action="task.lesson_plan.suggest",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
    )
    return result


@router.post("", response_model=TaskResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_task_route(
    request: TaskCreateRequest,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
) -> object:
    # API 只负责校验身份并创建 outbox；工作流实际执行由 Celery delivery 完成。
    try:
        task = await create_task(
            session,
            user,
            course_id=request.course_id,
            task_type=request.task_type,
            input_snapshot=dict(request.input),
        )
        emit_audit_event(
            action="task.create",
            outcome="success",
            actor_id=user.id,
            task_id=task.id,
            request_id=get_request_id(),
        )
        record_task_dispatch(task_type=request.task_type)
        return task
    except InvalidRoleTaskError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from error
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.get("", response_model=list[TaskResponse])
async def list_tasks_route(session: DbSession, user: CurrentUser) -> object:
    return await list_owned_tasks(session, user)


@router.get("/deletions", response_model=list[TaskDeletionResponse])
async def list_task_deletions_route(
    course_id: UUID, session: DbSession, user: CurrentUser
) -> object:
    return await list_owned_task_deletions(session, user, course_id=course_id)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task_route(
    task_id: UUID, session: DbSession, user: CurrentUser
) -> object:
    try:
        return await get_owned_task_detail(session, user, task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.post(
    "/{task_id}/retry",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_failed_task_route(
    task_id: UUID,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
) -> object:
    """Requeue a failed task and invoke its existing LangGraph thread/checkpoint."""
    try:
        return await retry_failed_task(session, user, task_id=task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except TaskRetryStateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.post(
    "/{task_id}/feedback",
    response_model=TaskFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_task_feedback_route(
    task_id: UUID,
    request: TaskFeedbackRequest,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
) -> object:
    try:
        result = await create_task_feedback(
            session,
            user,
            task_id=task_id,
            rating=request.rating,
            idempotency_key=idempotency_key.strip(),
        )
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except (TaskFeedbackStateError, TaskFeedbackConflictError) as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    emit_audit_event(
        action="task.feedback.create",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
        details={"rating": request.rating},
    )
    return result


@router.post(
    "/{task_id}/publish",
    response_model=ExercisePublicationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def publish_exercise_set(
    task_id: UUID,
    response: Response,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
) -> object:
    if not idempotency_key.strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_idempotency_key"
        )
    try:
        result = await publish_teacher_exercise(
            session,
            user,
            task_id=task_id,
        )
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ExercisePublicationStateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.status_code = (
        status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
    )
    emit_audit_event(
        action="task.exercise.publish",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
        details={"assigned_count": len(result.student_task_ids)},
    )
    assert result.task.version_id is not None
    return ExercisePublicationResponse(
        task_id=result.task.id,
        version_id=result.task.version_id,
        assigned_count=len(result.student_task_ids),
        student_task_ids=result.student_task_ids,
        published_at=result.published_at,
    )


@router.delete("/{task_id}", response_model=TaskDeletionResponse)
async def delete_task_route(
    task_id: UUID,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
) -> object:
    try:
        deleted = await delete_owned_preparation_task(session, user, task_id=task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except TaskDeletionStateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    emit_audit_event(
        action="task.delete",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
        details={
            "course_id": str(deleted.course_id),
            "prior_status": deleted.prior_status,
        },
    )
    return deleted


@router.post(
    "/{task_id}/resume",
    response_model=ManualReviewResumeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def resume_needs_attention_task(
    task_id: UUID,
    request: ManualReviewResumeRequest,
    response: Response,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
) -> object:
    idempotency_key = idempotency_key.strip()
    if not idempotency_key:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_idempotency_key"
        )
    try:
        result = await request_manual_review_resume(
            session,
            user,
            task_id=task_id,
            feedback=request.feedback,
            idempotency_key=idempotency_key,
        )
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except (ManualReviewStateError, ManualReviewConflictError) as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.status_code = (
        status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    )
    emit_audit_event(
        action="task.manual_review.resume",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
    )
    return result.outbox


@router.post(
    "/{task_id}/wrong-book-selection",
    response_model=WrongBookSelectionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def select_wrong_book_questions(
    task_id: UUID,
    request: WrongBookSelectionRequest,
    response: Response,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
) -> object:
    # API 输入能力感知的选择，输出持久 outbox；下一跳由恢复 worker 发布事件。
    try:
        result = await request_wrong_book_selection(
            session,
            user,
            task_id=task_id,
            selection=request.selection,
            requested_ids=request.selected_wrong_question_ids,
            idempotency_key=idempotency_key.strip(),
        )
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except (WrongBookSelectionStateError, WrongBookSelectionConflictError) as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    response.status_code = (
        status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    )
    emit_audit_event(
        action="task.wrong_book.select",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
    )
    return result.outbox


@router.get("/{task_id}/events")
async def stream_task_events(
    task_id: UUID,
    session: DbSession,
    user: CurrentUser,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    # SSE 从 PostgreSQL 回放进度，再使用 Redis 唤醒；Last-Event-ID 支持断线续传。
    try:
        await get_owned_task(session, user, task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    try:
        cursor = int(last_event_id or "0")
    except ValueError as error:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "invalid_last_event_id"
        ) from error
    if cursor < 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_last_event_id")

    async def body() -> AsyncIterator[str]:
        async for event in iter_progress_events(task_id, after_event_id=cursor):
            yield sse_message(event)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
