"""Task creation, ownership, and dispatch-outbox API contracts."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from uuid import UUID

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.main import app
from teaching_learning.tasks.models import TaskDispatchOutbox
from tests.factories import create_course, register_and_login
from tests.support import ApiActors


@pytest_asyncio.fixture(autouse=True)
async def clean_task_tables() -> AsyncIterator[None]:
    async def truncate() -> None:
        async with get_engine().begin() as connection:
            if await connection.scalar(
                text("SELECT to_regclass('public.task_dispatch_outbox') IS NOT NULL")
            ):
                await connection.execute(
                    text(
                        "TRUNCATE TABLE task_progress_events, task_deliveries, "
                        "task_dispatch_outbox, resume_outbox_events, audit_events, "
                        "approvals, artifacts, exercises, content_versions, tasks, "
                        "course_memberships, courses, refresh_tokens, users CASCADE"
                    )
                )

    await truncate()
    yield
    await truncate()


@pytest.fixture
def api() -> Iterator[ApiActors]:
    with ExitStack() as stack:
        teacher = stack.enter_context(TestClient(app))
        other_teacher = stack.enter_context(TestClient(app))
        student = stack.enter_context(TestClient(app))
        other_student = stack.enter_context(TestClient(app))
        register_and_login(teacher, role="teacher", identity="task_teacher")
        register_and_login(other_teacher, role="teacher", identity="task_other_teacher")
        register_and_login(student, identity="task_student")
        register_and_login(other_student, identity="task_other_student")
        yield ApiActors(teacher, other_teacher, student, other_student)


def _teacher_payload(course_id: UUID) -> dict[str, object]:
    return {
        "course_id": str(course_id),
        "task_type": "teacher_prep",
        "input": {
            "topic": "Newton's second law",
            "source_sections": [{"heading": "Core", "body": "F = ma"}],
        },
    }


def _student_payload(course_id: UUID) -> dict[str, object]:
    return {
        "course_id": str(course_id),
        "task_type": "student_review",
        "input": {
            "learning_goal": "Understand Newton's second law",
            "source_sections": [{"heading": "Core", "body": "F = ma"}],
        },
    }


async def test_create_is_202_and_commits_task_with_dispatch_outbox(
    api: ApiActors,
) -> None:
    course = create_course(api.teacher)

    response = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["task_type"] == "teacher_prep"
    async with get_sessionmaker()() as session:
        rows = await session.scalar(
            select(func.count(TaskDispatchOutbox.id)).where(
                TaskDispatchOutbox.task_id == UUID(body["id"]),
                TaskDispatchOutbox.status == "pending",
            )
        )
    assert rows == 1


def test_role_task_and_course_membership_are_enforced(api: ApiActors) -> None:
    course = create_course(api.teacher)
    joined = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    assert joined.status_code == 201

    assert (
        api.teacher.post("/api/tasks", json=_student_payload(course.id)).status_code
        == 422
    )
    assert (
        api.student.post("/api/tasks", json=_teacher_payload(course.id)).status_code
        == 422
    )
    created = api.student.post("/api/tasks", json=_student_payload(course.id))
    assert created.status_code == 202
    assert (
        api.other_student.post(
            "/api/tasks", json=_student_payload(course.id)
        ).status_code
        == 404
    )


def test_task_detail_and_list_are_strictly_owner_scoped(api: ApiActors) -> None:
    course = create_course(api.teacher)
    created = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
    assert created.status_code == 202
    task_id = created.json()["id"]

    assert api.teacher.get(f"/api/tasks/{task_id}").status_code == 200
    assert [row["id"] for row in api.teacher.get("/api/tasks").json()] == [task_id]
    assert api.other_teacher.get(f"/api/tasks/{task_id}").status_code == 404
    assert api.student.get(f"/api/tasks/{task_id}").status_code == 404
    assert api.other_teacher.get(f"/api/tasks/{task_id}/events").status_code == 404
    assert api.other_teacher.get("/api/tasks").json() == []


def test_create_requires_authentication_and_matching_csrf(api: ApiActors) -> None:
    course = create_course(api.teacher)
    with TestClient(app) as anonymous:
        assert (
            anonymous.post("/api/tasks", json=_teacher_payload(course.id)).status_code
            == 401
        )
    token = api.teacher.headers.pop("X-CSRF-Token")
    try:
        response = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
        assert response.status_code == 403
    finally:
        api.teacher.headers["X-CSRF-Token"] = token
