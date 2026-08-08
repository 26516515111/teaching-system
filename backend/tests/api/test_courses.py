import asyncio
import hashlib
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from teaching_learning.assessments.models import (
    Answer,
    AssessmentAttempt,
    Exercise,
    ExerciseType,
    ScoringMethod,
    Task,
    Weakness,
)
from teaching_learning.courses.service import join_course
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import User, UserRole
from teaching_learning.main import app
from tests.factories import create_course, register_and_login
from tests.support import ApiActors


@pytest_asyncio.fixture(autouse=True)
async def clean_course_tables() -> AsyncIterator[None]:
    async def truncate_if_migrated() -> None:
        async with get_engine().begin() as connection:
            courses_ready = await connection.scalar(
                text("SELECT to_regclass('public.course_memberships') IS NOT NULL")
            )
            if courses_ready:
                await connection.execute(
                    text(
                        "TRUNCATE TABLE course_memberships, courses, "
                        "refresh_tokens, users CASCADE"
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
        register_and_login(teacher, role="teacher", identity="course_teacher")
        register_and_login(
            other_teacher, role="teacher", identity="other_course_teacher"
        )
        register_and_login(student, identity="course_student")
        register_and_login(other_student, identity="other_student")
        yield ApiActors(
            teacher=teacher,
            other_teacher=other_teacher,
            student=student,
            other_student=other_student,
        )


def test_teacher_creates_course_and_student_joins(api: ApiActors) -> None:
    created = api.teacher.post(
        "/api/courses",
        json={"name": "高中物理", "subject": "物理", "grade": "高一"},
    )
    assert created.status_code == 201
    invite_code = created.json()["invite_code"]

    joined = api.student.post("/api/courses/join", json={"invite_code": invite_code})

    assert joined.status_code == 201
    assert joined.json()["course_id"] == created.json()["id"]


async def _seed_course_analytics(api: ApiActors) -> str:
    course = create_course(api.teacher)
    first_student_id = api.student.get("/api/auth/me").json()["id"]
    second_student_id = api.other_student.get("/api/auth/me").json()["id"]
    for client in (api.student, api.other_student):
        joined = client.post(
            "/api/courses/join", json={"invite_code": course.invite_code}
        )
        assert joined.status_code == 201

    now = datetime(2026, 7, 22, 8, 0, tzinfo=UTC)
    async with get_sessionmaker()() as session:
        first_task = Task(
            course_id=course.id,
            student_id=first_student_id,
            owner_id=first_student_id,
            owner_role=UserRole.STUDENT,
            status="completed",
        )
        second_task = Task(
            course_id=course.id,
            student_id=second_student_id,
            owner_id=second_student_id,
            owner_role=UserRole.STUDENT,
            status="waiting_answer",
        )
        session.add_all([first_task, second_task])
        await session.flush()
        vectors = Exercise(
            task_id=first_task.id,
            exercise_type=ExerciseType.OBJECTIVE,
            prompt="Vector question",
            standard_answer="B",
            knowledge_point="vectors",
            max_score=Decimal("5"),
        )
        proof = Exercise(
            task_id=first_task.id,
            exercise_type=ExerciseType.SUBJECTIVE,
            prompt="Proof question",
            rubric={"criteria": []},
            knowledge_point="proof",
            max_score=Decimal("5"),
        )
        session.add_all([vectors, proof])
        await session.flush()
        old_attempt = AssessmentAttempt(
            task_id=first_task.id,
            student_id=first_student_id,
            round_number=1,
            submitted_at=now - timedelta(days=1),
            total_score=Decimal("2"),
            total_possible=Decimal("10"),
            error_rate=Decimal("0.8"),
            idempotency_key="analytics-old",
            request_hash="a" * 64,
        )
        latest_attempt = AssessmentAttempt(
            task_id=first_task.id,
            student_id=first_student_id,
            round_number=2,
            submitted_at=now,
            total_score=Decimal("7"),
            total_possible=Decimal("10"),
            error_rate=Decimal("0.3"),
            idempotency_key="analytics-latest",
            request_hash="b" * 64,
        )
        session.add_all([old_attempt, latest_attempt])
        await session.flush()
        session.add_all(
            [
                Answer(
                    attempt_id=latest_attempt.id,
                    exercise_id=vectors.id,
                    response="B",
                    score=Decimal("5"),
                    possible=Decimal("5"),
                    scoring_method=ScoringMethod.RULE,
                    reason="correct",
                    criterion_evidence={},
                ),
                Answer(
                    attempt_id=latest_attempt.id,
                    exercise_id=proof.id,
                    response="partial",
                    score=Decimal("2"),
                    possible=Decimal("5"),
                    scoring_method=ScoringMethod.RUBRIC,
                    reason="partial",
                    criterion_evidence={},
                ),
                Weakness(
                    attempt_id=latest_attempt.id,
                    knowledge_point="proof",
                    earned=Decimal("2"),
                    possible=Decimal("5"),
                    score_ratio=Decimal("0.4"),
                    remediation="Review proof structure",
                ),
            ]
        )
        await session.commit()
    return str(course.id)


def test_course_analytics_aggregates_latest_attempts(api: ApiActors) -> None:
    course_id = asyncio.run(_seed_course_analytics(api))
    response = api.teacher.get(f"/api/courses/{course_id}/analytics")
    assert response.status_code == 200
    payload = response.json()
    assert payload["average_score_rate"] == 0.7
    assert payload["completion_rate"] == 0.5
    assert payload["knowledge_points"] == [
        {"knowledge_point": "proof", "mastery_rate": 0.4},
        {"knowledge_point": "vectors", "mastery_rate": 1.0},
    ]
    assert [student["average_score_rate"] for student in payload["students"]] == [
        0.0,
        0.7,
    ]
    assert payload["students"][0]["last_submitted_at"] is None
    assert payload["students"][1]["weaknesses"] == ["proof"]
    assert payload["students"][1]["last_submitted_at"] == "2026-07-22T08:00:00Z"
    assert payload["published_exercises"] == []


async def _seed_published_exercise_analytics(api: ApiActors) -> str:
    course = create_course(api.teacher)
    teacher_id = UUID(api.teacher.get("/api/auth/me").json()["id"])
    first_student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    second_student_id = UUID(api.other_student.get("/api/auth/me").json()["id"])
    for client in (api.student, api.other_student):
        joined = client.post(
            "/api/courses/join", json={"invite_code": course.invite_code}
        )
        assert joined.status_code == 201

    now = datetime(2026, 8, 6, 8, 0, tzinfo=UTC)
    async with get_sessionmaker()() as session:
        published_task = Task(
            course_id=course.id,
            owner_id=teacher_id,
            owner_role=UserRole.TEACHER,
            status="completed",
            task_type="teacher_exercise",
            input_snapshot={"published_at": now.isoformat()},
        )
        unpublished_task = Task(
            course_id=course.id,
            owner_id=teacher_id,
            owner_role=UserRole.TEACHER,
            status="completed",
            task_type="teacher_exercise",
            input_snapshot={"published_at": ""},
        )
        session.add_all([published_task, unpublished_task])
        await session.flush()
        published_exercise = Exercise(
            task_id=published_task.id,
            exercise_type=ExerciseType.OBJECTIVE,
            prompt="Published question",
            standard_answer="B",
            knowledge_point="vectors",
            max_score=Decimal("3"),
            created_at=now,
        )
        unanswered_exercise = Exercise(
            task_id=published_task.id,
            exercise_type=ExerciseType.SUBJECTIVE,
            prompt="No answer question",
            standard_answer=None,
            knowledge_point="proof",
            max_score=Decimal("2"),
            created_at=now + timedelta(seconds=1),
        )
        session.add_all(
            [
                published_exercise,
                unanswered_exercise,
                Exercise(
                    task_id=unpublished_task.id,
                    exercise_type=ExerciseType.OBJECTIVE,
                    prompt="Unpublished question",
                    standard_answer="A",
                    knowledge_point="hidden",
                    max_score=Decimal("1"),
                ),
            ]
        )
        await session.flush()

        first_task = Task(
            course_id=course.id,
            student_id=first_student_id,
            owner_id=first_student_id,
            owner_role=UserRole.STUDENT,
            status="completed",
            task_type="teacher_homework",
            input_snapshot={"homework_id": str(published_task.id)},
        )
        second_task = Task(
            course_id=course.id,
            student_id=second_student_id,
            owner_id=second_student_id,
            owner_role=UserRole.STUDENT,
            status="completed",
            task_type="teacher_homework",
            input_snapshot={"homework_id": str(published_task.id)},
        )
        deleted_task = Task(
            course_id=course.id,
            student_id=first_student_id,
            owner_id=first_student_id,
            owner_role=UserRole.STUDENT,
            status="completed",
            task_type="teacher_homework",
            input_snapshot={"homework_id": str(published_task.id)},
            deleted_at=now,
            deleted_by_id=first_student_id,
        )
        session.add_all([first_task, second_task, deleted_task])
        await session.flush()
        first_unanswered_copy = Exercise(
            task_id=first_task.id,
            exercise_type=ExerciseType.SUBJECTIVE,
            prompt=unanswered_exercise.prompt,
            standard_answer=None,
            knowledge_point="proof",
            max_score=Decimal("2"),
            created_at=now,
        )
        first_published_copy = Exercise(
            task_id=first_task.id,
            exercise_type=ExerciseType.OBJECTIVE,
            prompt=published_exercise.prompt,
            standard_answer=published_exercise.standard_answer,
            knowledge_point="vectors",
            max_score=Decimal("3"),
            created_at=now + timedelta(seconds=1),
        )
        second_unanswered_copy = Exercise(
            task_id=second_task.id,
            exercise_type=ExerciseType.SUBJECTIVE,
            prompt=unanswered_exercise.prompt,
            standard_answer=None,
            knowledge_point="proof",
            max_score=Decimal("2"),
            created_at=now,
        )
        second_published_copy = Exercise(
            task_id=second_task.id,
            exercise_type=ExerciseType.OBJECTIVE,
            prompt=published_exercise.prompt,
            standard_answer=published_exercise.standard_answer,
            knowledge_point="vectors",
            max_score=Decimal("3"),
            created_at=now + timedelta(seconds=1),
        )
        deleted_published_copy = Exercise(
            task_id=deleted_task.id,
            exercise_type=ExerciseType.OBJECTIVE,
            prompt=published_exercise.prompt,
            standard_answer=published_exercise.standard_answer,
            knowledge_point="vectors",
            max_score=Decimal("3"),
        )
        session.add_all(
            [
                first_unanswered_copy,
                first_published_copy,
                second_unanswered_copy,
                second_published_copy,
                deleted_published_copy,
            ]
        )
        await session.flush()
        first_task.input_snapshot = {
            "homework_id": str(published_task.id),
            "_source_exercise_ids_by_clone": {
                str(first_unanswered_copy.id): str(unanswered_exercise.id),
                str(first_published_copy.id): str(published_exercise.id),
            },
        }
        second_task.input_snapshot = {
            "homework_id": str(published_task.id),
            "_source_exercise_ids_by_clone": {
                str(second_unanswered_copy.id): str(unanswered_exercise.id),
                str(second_published_copy.id): str(published_exercise.id),
            },
        }
        deleted_task.input_snapshot = {
            "homework_id": str(published_task.id),
            "_source_exercise_ids_by_clone": {
                str(deleted_published_copy.id): str(published_exercise.id),
            },
        }
        old_attempt = AssessmentAttempt(
            task_id=first_task.id,
            student_id=first_student_id,
            round_number=1,
            submitted_at=now - timedelta(minutes=1),
            total_score=Decimal("0"),
            total_possible=Decimal("3"),
            error_rate=Decimal("1"),
            idempotency_key="published-old",
            request_hash="c" * 64,
        )
        first_latest_attempt = AssessmentAttempt(
            task_id=first_task.id,
            student_id=first_student_id,
            round_number=2,
            submitted_at=now,
            total_score=Decimal("3"),
            total_possible=Decimal("4"),
            error_rate=Decimal("0.25"),
            idempotency_key="published-latest",
            request_hash="d" * 64,
        )
        second_latest_attempt = AssessmentAttempt(
            task_id=second_task.id,
            student_id=second_student_id,
            round_number=1,
            submitted_at=now,
            total_score=Decimal("5"),
            total_possible=Decimal("5"),
            error_rate=Decimal("0"),
            idempotency_key="published-second",
            request_hash="e" * 64,
        )
        deleted_attempt = AssessmentAttempt(
            task_id=deleted_task.id,
            student_id=first_student_id,
            round_number=1,
            submitted_at=now,
            total_score=Decimal("3"),
            total_possible=Decimal("3"),
            error_rate=Decimal("0"),
            idempotency_key="published-deleted",
            request_hash="f" * 64,
        )
        session.add_all(
            [old_attempt, first_latest_attempt, second_latest_attempt, deleted_attempt]
        )
        await session.flush()
        session.add_all(
            [
                Answer(
                    attempt_id=old_attempt.id,
                    exercise_id=first_published_copy.id,
                    response="A",
                    score=Decimal("0"),
                    possible=Decimal("3"),
                    scoring_method=ScoringMethod.RULE,
                    reason="old",
                    criterion_evidence={},
                ),
                Answer(
                    attempt_id=first_latest_attempt.id,
                    exercise_id=first_published_copy.id,
                    response="B",
                    score=Decimal("1"),
                    possible=Decimal("2"),
                    scoring_method=ScoringMethod.RULE,
                    reason="partial",
                    criterion_evidence={},
                ),
                Answer(
                    attempt_id=second_latest_attempt.id,
                    exercise_id=second_published_copy.id,
                    response="B",
                    score=Decimal("3"),
                    possible=Decimal("3"),
                    scoring_method=ScoringMethod.RULE,
                    reason="correct",
                    criterion_evidence={},
                ),
                Answer(
                    attempt_id=first_latest_attempt.id,
                    exercise_id=first_unanswered_copy.id,
                    response="complete",
                    score=Decimal("2"),
                    possible=Decimal("2"),
                    scoring_method=ScoringMethod.RUBRIC,
                    reason="correct",
                    criterion_evidence={},
                ),
                Answer(
                    attempt_id=second_latest_attempt.id,
                    exercise_id=second_unanswered_copy.id,
                    response="complete",
                    score=Decimal("2"),
                    possible=Decimal("2"),
                    scoring_method=ScoringMethod.RUBRIC,
                    reason="correct",
                    criterion_evidence={},
                ),
                Answer(
                    attempt_id=deleted_attempt.id,
                    exercise_id=deleted_published_copy.id,
                    response="B",
                    score=Decimal("3"),
                    possible=Decimal("3"),
                    scoring_method=ScoringMethod.RULE,
                    reason="correct",
                    criterion_evidence={},
                ),
            ]
        )
        await session.commit()
    return str(course.id)


def test_course_analytics_lists_published_exercises_and_latest_answer_rates(
    api: ApiActors,
) -> None:
    course_id = asyncio.run(_seed_published_exercise_analytics(api))

    response = api.teacher.get(f"/api/courses/{course_id}/analytics")

    assert response.status_code == 200
    assert response.json()["average_score_rate"] == pytest.approx(8 / 9)
    exercises = {
        exercise["prompt"]: exercise
        for exercise in response.json()["published_exercises"]
    }
    assert exercises["Published question"].items() >= {
        "prompt": "Published question",
        "standard_answer": "B",
        "correct_rate": 0.5,
        "response_count": 2,
    }.items()
    assert exercises["No answer question"].items() >= {
        "prompt": "No answer question",
        "standard_answer": None,
        "correct_rate": 1.0,
        "response_count": 2,
    }.items()
    assert "Unpublished question" not in exercises


def test_course_analytics_rejects_non_owner_and_student(api: ApiActors) -> None:
    course = create_course(api.teacher)
    assert (
        api.other_teacher.get(f"/api/courses/{course.id}/analytics").status_code == 403
    )
    assert api.student.get(f"/api/courses/{course.id}/analytics").status_code == 403


def test_course_analytics_returns_empty_aggregates(api: ApiActors) -> None:
    course = create_course(api.teacher)
    response = api.teacher.get(f"/api/courses/{course.id}/analytics")
    assert response.status_code == 200
    assert response.json() == {
        "average_score_rate": 0.0,
        "completion_rate": 0.0,
        "knowledge_points": [],
        "students": [],
        "published_exercises": [],
    }


def test_student_cannot_create_course(api: ApiActors) -> None:
    response = api.student.post(
        "/api/courses",
        json={"name": "越权课程", "subject": "物理", "grade": "高一"},
    )

    assert response.status_code == 403


def test_create_uses_authenticated_teacher_as_owner(api: ApiActors) -> None:
    teacher_id = api.teacher.get("/api/auth/me").json()["id"]
    other_teacher_id = api.other_teacher.get("/api/auth/me").json()["id"]

    created = api.teacher.post(
        "/api/courses",
        json={
            "name": "Authenticated ownership",
            "subject": "Security",
            "grade": "Grade 10",
            "teacher_id": other_teacher_id,
            "role": "student",
        },
    )

    assert created.status_code == 201
    assert created.json()["teacher_id"] == teacher_id


async def test_invite_is_only_persisted_as_sha256_digest(api: ApiActors) -> None:
    course = create_course(api.teacher)

    async with get_engine().connect() as connection:
        stored_digest = await connection.scalar(
            text("SELECT invite_digest FROM courses WHERE id = :course_id"),
            {"course_id": course.id},
        )

    expected_digest = hashlib.sha256(course.invite_code.encode()).hexdigest()
    assert stored_digest == expected_digest
    assert stored_digest != course.invite_code


def test_course_mutations_require_matching_csrf_token(api: ApiActors) -> None:
    course = create_course(api.teacher)
    teacher_csrf = api.teacher.headers.pop("X-CSRF-Token")
    student_csrf = api.student.headers.pop("X-CSRF-Token")

    create_response = api.teacher.post(
        "/api/courses",
        json={"name": "Physics", "subject": "Physics", "grade": "Grade 10"},
    )
    join_response = api.student.post(
        "/api/courses/join", json={"invite_code": "not-a-valid-invite-code"}
    )
    rotate_response = api.teacher.post(f"/api/courses/{course.id}/invite/rotate")

    assert create_response.status_code == 403
    assert join_response.status_code == 403
    assert rotate_response.status_code == 403
    api.teacher.headers["X-CSRF-Token"] = teacher_csrf
    api.student.headers["X-CSRF-Token"] = student_csrf


def test_join_replay_is_idempotent(api: ApiActors) -> None:
    course = create_course(api.teacher)

    first = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    second = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]


def test_join_openapi_declares_created_and_idempotent_success() -> None:
    responses = app.openapi()["paths"]["/api/courses/join"]["post"]["responses"]

    assert "200" in responses
    assert "201" in responses


async def test_concurrent_join_replay_is_idempotent(api: ApiActors) -> None:
    course = create_course(api.teacher)
    sessionmaker = get_sessionmaker()

    async with sessionmaker() as first_session, sessionmaker() as second_session:
        first_student = await first_session.scalar(
            select(User).where(User.username == "user_course_student")
        )
        second_student = await second_session.scalar(
            select(User).where(User.username == "user_course_student")
        )
        assert first_student is not None and second_student is not None

        first, second = await asyncio.gather(
            join_course(first_session, first_student, course.invite_code),
            join_course(second_session, second_student, course.invite_code),
        )

    assert sorted((first.created, second.created)) == [False, True]
    assert first.membership.id == second.membership.id


def test_rotated_invite_invalidates_previous_code(api: ApiActors) -> None:
    course = create_course(api.teacher)

    rotated = api.teacher.post(f"/api/courses/{course.id}/invite/rotate")

    assert rotated.status_code == 200
    new_code = rotated.json()["invite_code"]
    assert new_code != course.invite_code
    assert (
        api.student.post(
            "/api/courses/join", json={"invite_code": course.invite_code}
        ).status_code
        == 404
    )
    assert (
        api.student.post(
            "/api/courses/join", json={"invite_code": new_code}
        ).status_code
        == 201
    )


def test_only_owner_teacher_can_rotate_invite_or_list_members(api: ApiActors) -> None:
    course = create_course(api.teacher)

    assert (
        api.other_teacher.post(f"/api/courses/{course.id}/invite/rotate").status_code
        == 403
    )
    assert api.other_teacher.get(f"/api/courses/{course.id}/members").status_code == 403


def test_only_members_can_view_course_and_teacher_can_list_members(
    api: ApiActors,
) -> None:
    course = create_course(api.teacher)
    assert api.other_student.get(f"/api/courses/{course.id}").status_code == 403
    assert (
        api.student.post(
            "/api/courses/join", json={"invite_code": course.invite_code}
        ).status_code
        == 201
    )

    assert api.student.get(f"/api/courses/{course.id}").status_code == 200
    members = api.teacher.get(f"/api/courses/{course.id}/members")
    assert members.status_code == 200
    assert [member["username"] for member in members.json()] == ["user_course_student"]


def test_course_lists_only_owned_or_joined_courses(api: ApiActors) -> None:
    owned = create_course(api.teacher, name="Owned course")
    other = create_course(api.other_teacher, name="Joined course")
    assert (
        api.student.post(
            "/api/courses/join", json={"invite_code": other.invite_code}
        ).status_code
        == 201
    )

    teacher_courses = api.teacher.get("/api/courses")
    student_courses = api.student.get("/api/courses")
    unrelated_courses = api.other_student.get("/api/courses")

    assert teacher_courses.status_code == 200
    assert [course["id"] for course in teacher_courses.json()] == [str(owned.id)]
    assert student_courses.status_code == 200
    assert [course["id"] for course in student_courses.json()] == [str(other.id)]
    assert unrelated_courses.status_code == 200
    assert unrelated_courses.json() == []
