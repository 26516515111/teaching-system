"""Role-owned approval read and decision endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response, status

from teaching_learning.approvals.schemas import (
    ApprovalRequest,
    ApprovalResponse,
    ApprovalViewResponse,
    ContentVersionResponse,
)
from teaching_learning.approvals.service import (
    ApprovalConflictError,
    ApprovalResult,
    ApprovalStateError,
    ApprovalTaskNotFoundError,
    approve_content,
    get_approval,
)
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.problems import get_request_id

router = APIRouter(prefix="/api/tasks", tags=["approvals"])

IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128)
]


def _response(result: ApprovalResult) -> ApprovalResponse:
    approval = result.approval
    return ApprovalResponse(
        id=approval.id,
        task_id=approval.task_id,
        content_version_id=approval.content_version_id,
        reviewer_id=approval.reviewer_id,
        decision=approval.decision,
        feedback=approval.feedback,
        decided_at=approval.decided_at,
        audit_event_id=result.audit_event.id,
        outbox_event_id=result.outbox_event.id,
    )


def _http_error(error: Exception) -> HTTPException:
    if isinstance(error, ApprovalTaskNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, (ApprovalStateError, ApprovalConflictError)):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    raise error


@router.get("/{task_id}/approval", response_model=ApprovalViewResponse)
async def read_approval(
    task_id: UUID, session: DbSession, user: CurrentUser
) -> ApprovalViewResponse:
    try:
        view = await get_approval(session, user, task_id=task_id)
    except (ApprovalTaskNotFoundError, ApprovalStateError) as error:
        raise _http_error(error) from error
    return ApprovalViewResponse(
        version=ContentVersionResponse.model_validate(view.version),
        approval=(
            _response(view.approval_result)
            if view.approval_result is not None
            else None
        ),
    )


@router.post("/{task_id}/approval", response_model=ApprovalResponse, status_code=202)
async def create_approval(
    task_id: UUID,
    request: ApprovalRequest,
    response: Response,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
    idempotency_key: IdempotencyKey,
) -> ApprovalResponse:
    # 审批接口只写入审批、审计和恢复事件；图的继续执行由 Celery 消费 outbox。
    del csrf_token
    idempotency_key = idempotency_key.strip()
    if not idempotency_key:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_idempotency_key"
        )
    try:
        result = await approve_content(
            session,
            user,
            task_id=task_id,
            idempotency_key=idempotency_key,
            request=request,
        )
    except (
        ApprovalTaskNotFoundError,
        ApprovalStateError,
        ApprovalConflictError,
    ) as error:
        raise _http_error(error) from error
    response.status_code = (
        status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    )
    emit_audit_event(
        action="approval.decide",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
        details={"decision": request.decision.value},
    )
    return _response(result)
