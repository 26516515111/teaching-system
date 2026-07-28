import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from teaching_learning.assessments.models import Answer, AssessmentAttempt, Weakness
from teaching_learning.assessments.router import get_subjective_scorer
from teaching_learning.assessments.schemas import (
    AttemptSubmitRequest,
    CriterionScore,
    RubricEvidence,
    RubricScore,
)
from teaching_learning.assessments.service import submit_attempt
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import User
from teaching_learning.main import app
from tests.factories import (
    OBJECTIVE_EXERCISE_ID,
    SUBJECTIVE_EXERCISE_ID,
    answer_payload,
    create_student_task,
    register_and_login,
)
from tests.support import ApiActors, TaskDto


class ValidSubjectiveScorer:
    async def score(self, *, exercise_id: UUID, answer: str) -> RubricScore:
        del exercise_id, answer
        return RubricScore(
            criteria=[
                CriterionScore(
                    criterion="reasoning",
                    score=2,
                    max_score=3,
                    reason="one step omitted",
                    evidence=[
                        RubricEvidence(
                            reference="answer:0-29",
                            quote="Force determines acceleration",
                        )
                    ],
                ),
                CriterionScore(
                    criterion="conclusion",
                    score=2,
                    max_score=2,
                    reason="correct conclusion",
                    evidence=[RubricEvidence(reference="answer:34-37", quote="a=2")],
                ),
            ],
            reason="mostly correct",
        )


class UntraceableSubjectiveScorer:
    async def score(self, *, exercise_id: UUID, answer: str) -> RubricScore:
        score = await ValidSubjectiveScorer().score(
            exercise_id=exercise_id, answer=answer
        )
        score.criteria[0].evidence[0] = RubricEvidence(
            reference="answer:0-4", quote="wrong"
        )
        return score


class InvalidRawSubjectiveScorer:
    async def score(self, *, exercise_id: UUID, answer: str) -> object:
        del exercise_id, answer
        return {"criteria": [], "reason": "provider bypassed schema", "extra": True}


def invalid_constructed_rubric() -> RubricScore:
    return RubricScore.model_construct(
        criteria=[
            CriterionScore.model_construct(
                criterion="reasoning",
                score=-1,
                max_score=3,
                reason="",
                evidence=[
                    RubricEvidence(
                        reference="answer:0-29",
                        quote="Force determines acceleration",
                    )
                ],
            ),
            CriterionScore.model_construct(
                criterion="conclusion",
                score=5,
                max_score=2,
                reason="invalid over-score",
                evidence=[RubricEvidence(reference="answer:34-37", quote="a=2")],
            ),
        ],
        reason="",
    )


class ConstructedInvalidSubjectiveScorer:
    def __init__(self) -> None:
        self.calls = 0

    async def score(self, *, exercise_id: UUID, answer: str) -> RubricScore:
        del exercise_id, answer
        self.calls += 1
        return invalid_constructed_rubric()


class MutatedInvalidSubjectiveScorer:
    def __init__(self) -> None:
        self.calls = 0

    async def score(self, *, exercise_id: UUID, answer: str) -> RubricScore:
        self.calls += 1
        score = await ValidSubjectiveScorer().score(
            exercise_id=exercise_id, answer=answer
        )
        score.criteria[0].score = -1  # type: ignore[assignment]
        score.criteria[0].reason = ""
        score.criteria[1].score = 5  # type: ignore[assignment]
        return score


@pytest_asyncio.fixture(autouse=True)
async def clean_assessment_tables() -> AsyncIterator[None]:
    async def truncate_if_migrated() -> None:
        async with get_engine().begin() as connection:
            ready = await connection.scalar(
                text("SELECT to_regclass('public.assessment_attempts') IS NOT NULL")
            )
            if ready:
                await connection.execute(
                    text(
                        "TRUNCATE TABLE weaknesses, answers, assessment_attempts, "
                        "exercises, tasks, refresh_tokens, users CASCADE"
                    )
                )

    await truncate_if_migrated()
    yield
    await truncate_if_migrated()


@pytest.fixture
def api() -> Iterator[ApiActors]:
    with ExitStack() as stack:
        teacher = stack.enter_context(TestClient(app))
        other_teacher = stack.enter_context(TestClient(app))
        student = stack.enter_context(TestClient(app))
        other_student = stack.enter_context(TestClient(app))
        register_and_login(teacher, role="teacher", identity="attempt_teacher")
        register_and_login(
            other_teacher, role="teacher", identity="other_attempt_teacher"
        )
        register_and_login(student, identity="attempt_student")
        register_and_login(other_student, identity="other_attempt_student")
        yield ApiActors(teacher, other_teacher, student, other_student)


@pytest_asyncio.fixture
async def student_task(api: ApiActors) -> TaskDto:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        return await create_student_task(session, student_id=student_id)


def test_attempt_submission_is_idempotent(
    api: ApiActors, student_task: TaskDto
) -> None:
    headers = {"Idempotency-Key": "attempt-1"}

    first = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers=headers,
    )
    second = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers=headers,
    )

    assert first.status_code == 202, first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert first.json()["total_score"] == "5.00"
    assert first.json()["total_possible"] == "5.00"
    assert first.json()["error_rate"] == "0.0000"


async def test_replay_does_not_duplicate_children(
    api: ApiActors, student_task: TaskDto
) -> None:
    headers = {"Idempotency-Key": "children-once"}
    for _ in range(2):
        response = api.student.post(
            f"/api/tasks/{student_task.id}/attempts",
            json=answer_payload(objective_answer="A"),
            headers=headers,
        )
        assert response.status_code in {200, 202}

    async with get_engine().connect() as connection:
        counts = [
            await connection.scalar(select(func.count(model.id)))
            for model in (AssessmentAttempt, Answer, Weakness)
        ]
    assert counts == [1, 1, 1]


def test_same_key_with_different_payload_is_conflict(
    api: ApiActors, student_task: TaskDto
) -> None:
    headers = {"Idempotency-Key": "payload-bound"}
    first = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers=headers,
    )
    conflict = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(objective_answer="A"),
        headers=headers,
    )

    assert first.status_code == 202
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "idempotency_key_payload_mismatch"


def test_wrong_owner_gets_non_enumerating_404(
    api: ApiActors, student_task: TaskDto
) -> None:
    response = api.other_student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers={"Idempotency-Key": "wrong-owner"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "task_not_found"


def test_teacher_also_gets_non_enumerating_404(
    api: ApiActors, student_task: TaskDto
) -> None:
    response = api.teacher.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers={"Idempotency-Key": "teacher-owner-probe"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "task_not_found"


def test_attempt_submission_requires_matching_csrf(
    api: ApiActors, student_task: TaskDto
) -> None:
    csrf = api.student.headers.pop("X-CSRF-Token")
    response = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers={"Idempotency-Key": "missing-csrf"},
    )
    api.student.headers["X-CSRF-Token"] = csrf

    assert response.status_code == 403


@pytest.mark.parametrize("status", ["draft", "completed"])
async def test_only_waiting_answer_task_accepts_submission(
    api: ApiActors, status: str
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(session, student_id=student_id, status=status)

    response = api.student.post(
        f"/api/tasks/{task.id}/attempts",
        json=answer_payload(),
        headers={"Idempotency-Key": f"state-{status}"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "task_not_waiting_answer"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Idempotency-Key": ""},
        {"Idempotency-Key": " "},
        {"Idempotency-Key": "x" * 129},
    ],
)
def test_idempotency_key_is_required_and_bounded(
    api: ApiActors, student_task: TaskDto, headers: dict[str, str]
) -> None:
    response = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(),
        headers=headers,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"answers": []},
        {
            "answers": [
                {"exercise_id": str(OBJECTIVE_EXERCISE_ID), "answer": "B"},
                {"exercise_id": str(OBJECTIVE_EXERCISE_ID), "answer": "B"},
            ]
        },
        {"answers": [{"exercise_id": str(uuid4()), "answer": "B"}]},
        {
            "answers": [
                {
                    "exercise_id": str(OBJECTIVE_EXERCISE_ID),
                    "answer": "B",
                    "score": 999,
                    "evidence": [{"secret": "client supplied"}],
                }
            ]
        },
        {"answers": [{"exercise_id": str(OBJECTIVE_EXERCISE_ID), "answer": " "}]},
    ],
)
def test_invalid_exercise_or_answer_payload_is_rejected(
    api: ApiActors, student_task: TaskDto, payload: dict[str, object]
) -> None:
    response = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=payload,
        headers={"Idempotency-Key": uuid4().hex},
    )

    assert response.status_code == 422


def test_objective_answer_must_be_one_of_server_options(
    api: ApiActors, student_task: TaskDto
) -> None:
    response = api.student.post(
        f"/api/tasks/{student_task.id}/attempts",
        json=answer_payload(objective_answer="not-an-option"),
        headers={"Idempotency-Key": "invalid-option"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "invalid_answer"


async def test_subjective_rubric_evidence_and_weakness_are_server_generated(
    api: ApiActors,
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(
            session, student_id=student_id, include_subjective=True
        )
    scorer = ValidSubjectiveScorer()
    app.dependency_overrides[get_subjective_scorer] = lambda: scorer
    try:
        response = api.student.post(
            f"/api/tasks/{task.id}/attempts",
            json=answer_payload(include_subjective=True),
            headers={"Idempotency-Key": "subjective-evidence"},
        )
    finally:
        app.dependency_overrides.pop(get_subjective_scorer, None)

    assert response.status_code == 202, response.text
    assert response.json()["total_score"] == "9.00"
    assert response.json()["total_possible"] == "10.00"
    async with get_sessionmaker()() as session:
        subjective = await session.scalar(
            select(Answer).where(Answer.exercise_id == SUBJECTIVE_EXERCISE_ID)
        )
        weaknesses = list(
            await session.scalars(
                select(Weakness).where(
                    Weakness.attempt_id == UUID(response.json()["id"])
                )
            )
        )
    assert subjective is not None
    assert subjective.scoring_method == "rubric"
    assert subjective.criterion_evidence["criteria"][0]["evidence"][0] == {
        "reference": "answer:0-29",
        "quote": "Force determines acceleration",
    }
    assert weaknesses == []


async def test_untraceable_subjective_evidence_rolls_back_whole_attempt(
    api: ApiActors,
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(
            session, student_id=student_id, include_subjective=True
        )
    app.dependency_overrides[get_subjective_scorer] = lambda: (
        UntraceableSubjectiveScorer()
    )
    try:
        response = api.student.post(
            f"/api/tasks/{task.id}/attempts",
            json=answer_payload(include_subjective=True),
            headers={"Idempotency-Key": "untraceable-evidence"},
        )
    finally:
        app.dependency_overrides.pop(get_subjective_scorer, None)

    assert response.status_code == 502
    assert response.json()["detail"] == "invalid_subjective_score"
    async with get_engine().connect() as connection:
        attempt_count = await connection.scalar(
            select(func.count(AssessmentAttempt.id))
        )
        answer_count = await connection.scalar(select(func.count(Answer.id)))
    assert (attempt_count, answer_count) == (0, 0)


async def test_raw_invalid_provider_result_is_rejected_and_rolled_back(
    api: ApiActors,
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(
            session, student_id=student_id, include_subjective=True
        )
    app.dependency_overrides[get_subjective_scorer] = lambda: (
        InvalidRawSubjectiveScorer()
    )
    try:
        response = api.student.post(
            f"/api/tasks/{task.id}/attempts",
            json=answer_payload(include_subjective=True),
            headers={"Idempotency-Key": "invalid-raw-provider"},
        )
    finally:
        app.dependency_overrides.pop(get_subjective_scorer, None)

    assert response.status_code == 502
    assert response.json()["detail"] == "invalid_subjective_score"
    async with get_engine().connect() as connection:
        assert await connection.scalar(select(func.count(AssessmentAttempt.id))) == 0


@pytest.mark.parametrize(
    "scorer_type",
    [ConstructedInvalidSubjectiveScorer, MutatedInvalidSubjectiveScorer],
)
async def test_invalid_rubric_instance_is_deeply_revalidated_and_rolled_back(
    api: ApiActors,
    scorer_type: type[
        ConstructedInvalidSubjectiveScorer | MutatedInvalidSubjectiveScorer
    ],
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(
            session, student_id=student_id, include_subjective=True
        )
    scorer = scorer_type()
    app.dependency_overrides[get_subjective_scorer] = lambda: scorer
    try:
        response = api.student.post(
            f"/api/tasks/{task.id}/attempts",
            json=answer_payload(include_subjective=True),
            headers={"Idempotency-Key": f"invalid-instance-{scorer_type.__name__}"},
        )
    finally:
        app.dependency_overrides.pop(get_subjective_scorer, None)

    assert response.status_code == 502
    assert response.json()["detail"] == "invalid_subjective_score"
    assert scorer.calls == 1
    async with get_engine().connect() as connection:
        counts = [
            await connection.scalar(select(func.count(model.id)))
            for model in (AssessmentAttempt, Answer, Weakness)
        ]
    assert counts == [0, 0, 0]


async def test_concurrent_submission_uses_database_idempotency_constraint(
    api: ApiActors, student_task: TaskDto
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    request = AttemptSubmitRequest.model_validate(answer_payload())
    sessionmaker = get_sessionmaker()
    scorer = ValidSubjectiveScorer()

    async with sessionmaker() as first_session, sessionmaker() as second_session:
        first_student = await first_session.get(User, student_id)
        second_student = await second_session.get(User, student_id)
        assert first_student is not None and second_student is not None
        first, second = await asyncio.gather(
            submit_attempt(
                first_session,
                first_student,
                task_id=student_task.id,
                idempotency_key="concurrent-key",
                request=request,
                subjective_scorer=scorer,
            ),
            submit_attempt(
                second_session,
                second_student,
                task_id=student_task.id,
                idempotency_key="concurrent-key",
                request=request,
                subjective_scorer=scorer,
            ),
        )

    assert sorted((first.created, second.created)) == [False, True]
    assert first.attempt.id == second.attempt.id
    async with get_engine().connect() as connection:
        count = await connection.scalar(select(func.count(AssessmentAttempt.id)))
    assert count == 1
