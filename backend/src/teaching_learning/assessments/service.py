"""Atomic attempt submission, idempotency, and server-side scoring."""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import (
    Answer,
    AssessmentAttempt,
    Exercise,
    ExerciseType,
    ScoringMethod,
    Task,
    Weakness,
)
from teaching_learning.assessments.schemas import AnswerReview, AttemptSubmitRequest, RubricScore
from teaching_learning.assessments.scoring import (
    AnswerScore,
    aggregate_weaknesses,
    score_objective,
    validate_rubric_score,
)
from teaching_learning.db import utc_now
from teaching_learning.identity.models import User, UserRole


class TaskNotFoundError(LookupError):
    pass


class TaskStateError(ValueError):
    pass


class InvalidExerciseSetError(ValueError):
    pass


class InvalidAnswerError(ValueError):
    pass


class IdempotencyConflictError(ValueError):
    pass


class SubjectiveScoringError(RuntimeError):
    pass


class SubjectiveScorer(Protocol):
    """Injectable boundary for Task 8 rubric scoring providers."""

    async def score(self, *, exercise_id: UUID, answer: str) -> object: ...


@dataclass(frozen=True)
class AttemptResult:
    attempt: AssessmentAttempt
    created: bool
    answer_reviews: list[AnswerReview]


def _request_hash(request: AttemptSubmitRequest) -> str:
    canonical_answers = sorted(
        request.model_dump(mode="json")["answers"], key=lambda item: item["exercise_id"]
    )
    canonical = json.dumps(
        {"answers": canonical_answers},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _lock_id(task_id: UUID, student_id: UUID) -> int:
    digest = hashlib.sha256(f"{task_id}:{student_id}".encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


async def _lock_student_task(
    session: AsyncSession, task_id: UUID, student_id: UUID
) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"),
        {"lock_id": _lock_id(task_id, student_id)},
    )


def _rubric_criteria(exercise: Exercise) -> dict[str, Decimal]:
    rubric = exercise.rubric
    if not isinstance(rubric, dict):
        raise SubjectiveScoringError("invalid_exercise_rubric")
    raw_criteria = rubric.get("criteria")
    if not isinstance(raw_criteria, list):
        raise SubjectiveScoringError("invalid_exercise_rubric")
    criteria: dict[str, Decimal] = {}
    for raw in raw_criteria:
        if not isinstance(raw, dict):
            raise SubjectiveScoringError("invalid_exercise_rubric")
        name = raw.get("criterion")
        maximum = raw.get("max_score")
        if not isinstance(name, str) or not name.strip() or name in criteria:
            raise SubjectiveScoringError("invalid_exercise_rubric")
        try:
            criteria[name] = Decimal(str(maximum))
        except Exception as error:
            raise SubjectiveScoringError("invalid_exercise_rubric") from error
    return criteria


async def _score_answer(
    exercise: Exercise,
    submitted: str,
    subjective_scorer: SubjectiveScorer,
) -> tuple[Decimal, ScoringMethod, str, dict[str, object]]:
    # 评分在服务端完成，学生提交只提供答案；结果中的 error_rate 和 evidence
    # 会成为学生图 await_answer 节点恢复时使用的状态。
    possible = Decimal(str(exercise.max_score))
    if exercise.exercise_type is ExerciseType.OBJECTIVE:
        options = exercise.options
        if (
            not isinstance(options, list)
            or not options
            or not all(isinstance(option, str) for option in options)
            or exercise.standard_answer not in options
        ):
            raise SubjectiveScoringError("invalid_exercise_configuration")
        if submitted not in options:
            raise InvalidAnswerError("invalid_answer")
        result = score_objective(
            answer=submitted,
            expected=exercise.standard_answer,
            max_score=possible,
        )
        return result.score, ScoringMethod.RULE, result.reason, {"criteria": []}
    raw_provider_score = await subjective_scorer.score(
        exercise_id=exercise.id, answer=submitted
    )
    try:
        provider_payload = (
            raw_provider_score.model_dump(mode="python", warnings=False)
            if isinstance(raw_provider_score, BaseModel)
            else raw_provider_score
        )
        provider_score = RubricScore.model_validate(provider_payload)
        result = validate_rubric_score(
            provider_score,
            expected_criteria=_rubric_criteria(exercise),
            max_score=possible,
            answer=submitted,
        )
    except ValueError as error:
        raise SubjectiveScoringError("invalid_subjective_score") from error
    return (
        result.score,
        ScoringMethod.RUBRIC,
        result.reason,
        provider_score.model_dump(mode="json"),
    )


async def _find_existing(
    session: AsyncSession,
    *,
    task_id: UUID,
    student_id: UUID,
    idempotency_key: str,
) -> AssessmentAttempt | None:
    existing: AssessmentAttempt | None = await session.scalar(
        select(AssessmentAttempt).where(
            AssessmentAttempt.task_id == task_id,
            AssessmentAttempt.student_id == student_id,
            AssessmentAttempt.idempotency_key == idempotency_key,
        )
    )
    return existing


async def submit_attempt(
    session: AsyncSession,
    student: User,
    *,
    task_id: UUID,
    idempotency_key: str,
    request: AttemptSubmitRequest,
    subjective_scorer: SubjectiveScorer,
) -> AttemptResult:
    """Validate, score, and persist one complete attempt in one transaction."""

    # 评分结果、每题答案、薄弱点和任务完成状态在同一事务提交，
    # 作答不再依赖生成工作流或 checkpoint 恢复。
    if student.role is not UserRole.STUDENT:
        raise TaskNotFoundError("task_not_found")
    payload_hash = _request_hash(request)
    await _lock_student_task(session, task_id, student.id)
    task = await session.scalar(
        select(Task).where(Task.id == task_id, Task.student_id == student.id)
    )
    if task is None:
        await session.rollback()
        raise TaskNotFoundError("task_not_found")
    existing = await _find_existing(
        session,
        task_id=task_id,
        student_id=student.id,
        idempotency_key=idempotency_key,
    )
    if existing is not None:
        if existing.request_hash != payload_hash:
            await session.rollback()
            raise IdempotencyConflictError("idempotency_key_payload_mismatch")
        await session.commit()
        reviews = await _load_answer_reviews(session, existing.id)
        return AttemptResult(existing, False, reviews)
    completed_assessment = task.status == "completed" and task.task_type in {
        "self_exercise",
        "teacher_homework",
    }
    if task.status != "waiting_answer" and not completed_assessment:
        await session.rollback()
        raise TaskStateError("task_not_waiting_answer")

    exercises = list(
        await session.scalars(
            select(Exercise).where(Exercise.task_id == task.id).order_by(Exercise.id)
        )
    )
    submitted_by_id = {answer.exercise_id: answer.answer for answer in request.answers}
    if not exercises or set(submitted_by_id) != {exercise.id for exercise in exercises}:
        await session.rollback()
        raise InvalidExerciseSetError("invalid_exercise_set")

    scored: list[
        tuple[Exercise, str, Decimal, ScoringMethod, str, dict[str, object]]
    ] = []
    for exercise in exercises:
        submitted = submitted_by_id[exercise.id]
        earned, method, reason, evidence = await _score_answer(
            exercise, submitted, subjective_scorer
        )
        scored.append((exercise, submitted, earned, method, reason, evidence))
    total_score = sum((item[2] for item in scored), Decimal("0"))
    total_possible = sum(
        (Decimal(str(item[0].max_score)) for item in scored), Decimal("0")
    )
    error_rate = (total_possible - total_score) / total_possible
    rounds = await session.scalar(
        select(func.count(AssessmentAttempt.id)).where(
            AssessmentAttempt.task_id == task.id,
            AssessmentAttempt.student_id == student.id,
        )
    )
    attempt = AssessmentAttempt(
        task_id=task.id,
        student_id=student.id,
        round_number=int(rounds or 0) + 1,
        submitted_at=utc_now(),
        total_score=total_score,
        total_possible=total_possible,
        error_rate=error_rate,
        idempotency_key=idempotency_key,
        request_hash=payload_hash,
    )
    session.add(attempt)
    await session.flush()
    answer_scores: list[AnswerScore] = []
    for exercise, submitted, earned, method, reason, evidence in scored:
        possible = Decimal(str(exercise.max_score))
        session.add(
            Answer(
                attempt_id=attempt.id,
                exercise_id=exercise.id,
                response=submitted,
                score=earned,
                possible=possible,
                scoring_method=method,
                reason=reason,
                criterion_evidence=evidence,
            )
        )
        answer_scores.append(AnswerScore(exercise.knowledge_point, earned, possible))
    for weakness in aggregate_weaknesses(answer_scores):
        session.add(
            Weakness(
                attempt_id=attempt.id,
                knowledge_point=weakness.knowledge_point,
                earned=weakness.earned,
                possible=weakness.possible,
                score_ratio=weakness.score_ratio,
                remediation=weakness.remediation,
            )
        )
    task.status = "completed"
    task.error = None
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        concurrent = await _find_existing(
            session,
            task_id=task_id,
            student_id=student.id,
            idempotency_key=idempotency_key,
        )
        if concurrent is None or concurrent.request_hash != payload_hash:
            raise
        reviews = await _load_answer_reviews(session, concurrent.id)
        return AttemptResult(concurrent, False, reviews)
    await session.refresh(attempt)
    reviews = [
        AnswerReview(
            exercise_id=exercise.id,
            answer=submitted,
            score=earned,
            possible=Decimal(str(exercise.max_score)),
            correct=earned == Decimal(str(exercise.max_score)),
            reference_answer=exercise.standard_answer,
            reason=reason,
        )
        for exercise, submitted, earned, _method, reason, _evidence in scored
    ]
    return AttemptResult(attempt, True, reviews)


async def _load_answer_reviews(
    session: AsyncSession, attempt_id: UUID
) -> list[AnswerReview]:
    rows = await session.execute(
        select(Answer, Exercise)
        .join(Exercise, Exercise.id == Answer.exercise_id)
        .where(Answer.attempt_id == attempt_id)
        .order_by(Exercise.created_at, Exercise.id)
    )
    return [
        AnswerReview(
            exercise_id=exercise.id,
            answer=answer.response,
            score=answer.score,
            possible=answer.possible,
            correct=answer.score == answer.possible,
            reference_answer=exercise.standard_answer,
            reason=answer.reason,
        )
        for answer, exercise in rows
    ]
