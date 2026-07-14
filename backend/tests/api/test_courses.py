import asyncio
import hashlib
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from teaching_learning.courses.service import join_course
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import User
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
