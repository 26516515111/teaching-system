"""Student assessment-attempt submission route."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from teaching_learning.assessments.schemas import (
    AttemptResponse,
    AttemptSubmitRequest,
    RubricScore,
)
from teaching_learning.assessments.service import (
    IdempotencyConflictError,
    InvalidAnswerError,
    InvalidExerciseSetError,
    SubjectiveScorer,
    SubjectiveScoringError,
    TaskNotFoundError,
    TaskStateError,
    submit_attempt,
)
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.problems import get_request_id

router = APIRouter(prefix="/api/tasks", tags=["assessments"])


class UnavailableSubjectiveScorer:
    async def score(self, *, exercise_id: UUID, answer: str) -> RubricScore:
        del exercise_id, answer
        raise SubjectiveScoringError("subjective_scorer_unavailable")


def get_subjective_scorer() -> SubjectiveScorer:
    """Injection point for a provider that returns a strict RubricScore."""

    return UnavailableSubjectiveScorer()


SubjectiveScorerDependency = Annotated[SubjectiveScorer, Depends(get_subjective_scorer)]
IdempotencyKey = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128),
]


@router.post("/{task_id}/attempts", response_model=AttemptResponse, status_code=202)
async def create_attempt(
    task_id: UUID,
    request: AttemptSubmitRequest,
    response: Response,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
    idempotency_key: IdempotencyKey,
    subjective_scorer: SubjectiveScorerDependency,
) -> AttemptResponse:
    # 答题提交由服务端独立评分并完成任务；不触发题目生成图、interrupt 或 checkpoint 恢复。
    del csrf_token
    idempotency_key = idempotency_key.strip()
    if not idempotency_key:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_idempotency_key"
        )
    try:
        result = await submit_attempt(
            session,
            user,
            task_id=task_id,
            idempotency_key=idempotency_key,
            request=request,
            subjective_scorer=subjective_scorer,
        )
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except TaskStateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except IdempotencyConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except InvalidExerciseSetError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error
    except InvalidAnswerError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error
    except SubjectiveScoringError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    response.status_code = (
        status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    )
    emit_audit_event(
        action="answer.submit",
        outcome="success",
        actor_id=user.id,
        task_id=task_id,
        request_id=get_request_id(),
        details={"attempt_id": str(result.attempt.id)},
    )
    return AttemptResponse.model_validate(result.attempt).model_copy(
        update={"answer_reviews": result.answer_reviews}
    )
