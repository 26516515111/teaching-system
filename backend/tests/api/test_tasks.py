"""Task creation, ownership, and dispatch-outbox API contracts."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from teaching_learning.assessments.models import Task
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.main import app
from teaching_learning.tasks.models import (
    ManualReviewResumeOutbox,
    TaskDelivery,
    TaskDispatchOutbox,
    WrongBookSelectionOutbox,
)
from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft
from teaching_learning.workflows.exercise_store import SqlExerciseSetStore
from tests.factories import (
    OBJECTIVE_EXERCISE_ID,
    create_course,
    create_student_task,
    register_and_login,
)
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
                        "manual_review_resume_outbox, task_dispatch_outbox, "
                        "resume_outbox_events, audit_events, "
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


async def test_teacher_publishes_exercises_to_active_students_idempotently(
    api: ApiActors,
) -> None:
    course = create_course(api.teacher)
    joined = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    assert joined.status_code == 201
    created = api.teacher.post(
        "/api/tasks",
        json={
            "course_id": str(course.id),
            "task_type": "teacher_exercise",
            "input": {
                "source_type": "text",
                "question_text": "2 + 2 = ?",
                "teacher_answer": "4",
            },
        },
    )
    assert created.status_code == 202
    task_id = UUID(created.json()["id"])
    async with get_sessionmaker()() as session:
        await SqlExerciseSetStore(session).persist_generated_set(
            task_id=task_id,
            course_id=course.id,
            questions=[
                ExerciseDraft(
                    exercise_type="objective",
                    prompt="2 + 2 = ?",
                    options=["3", "4"],
                    standard_answer="4",
                    knowledge_point="addition",
                    max_score=Decimal("2"),
                )
            ],
        )

    detail = api.teacher.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "waiting_approval"
    assert detail.json()["waiting_reason"] == "teacher_confirmation_required"

    endpoint = f"/api/tasks/{task_id}/publish"
    first = api.teacher.post(endpoint, headers={"Idempotency-Key": "publish-1"})
    replay = api.teacher.post(endpoint, headers={"Idempotency-Key": "publish-2"})

    assert first.status_code == 201, first.text
    assert replay.status_code == 200, replay.text
    assert first.json()["assigned_count"] == 1
    assert replay.json()["student_task_ids"] == first.json()["student_task_ids"]
    assert (
        api.other_teacher.post(
            endpoint, headers={"Idempotency-Key": "forbidden"}
        ).status_code
        == 404
    )
    assert (
        api.student.post(
            endpoint, headers={"Idempotency-Key": "student-forbidden"}
        ).status_code
        == 404
    )

    student_tasks = api.student.get("/api/tasks").json()
    assert len(student_tasks) == 1
    assert student_tasks[0]["task_type"] == "teacher_homework"
    assert student_tasks[0]["status"] == "queued"
    assert student_tasks[0]["input_snapshot"]["homework_id"] == str(task_id)
    assert api.other_student.get("/api/tasks").json() == []

    async with get_sessionmaker()() as session:
        assigned_id = UUID(first.json()["student_task_ids"][0])
        outbox_count = await session.scalar(
            select(func.count(TaskDispatchOutbox.id)).where(
                TaskDispatchOutbox.task_id == assigned_id
            )
        )
    assert outbox_count == 1


def test_role_task_and_course_membership_are_enforced(api: ApiActors) -> None:
    course = create_course(api.teacher)
    joined = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    assert joined.status_code == 201

    assert (
        api.teacher.post("/api/tasks", json=_student_payload(course.id)).status_code
        == 403
    )
    assert (
        api.student.post("/api/tasks", json=_teacher_payload(course.id)).status_code
        == 403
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


def test_teacher_can_request_structured_lesson_plan_suggestion(
    api: ApiActors, monkeypatch: pytest.MonkeyPatch
) -> None:
    from teaching_learning.providers.fake import FakeChatProvider

    monkeypatch.setattr(
        "teaching_learning.tasks.router.chat_provider", lambda: FakeChatProvider()
    )
    course = create_course(api.teacher)
    payload = {
        "course_id": str(course.id),
        "material_ids": [],
        "topic": "牛顿定律",
        "reference_content": "",
    }

    response = api.teacher.post("/api/tasks/lesson-plan-suggestion", json=payload)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "topic": "牛顿定律",
        "reference_content": "围绕牛顿定律设计教学目标、活动与课堂评价。",
    }
    assert (
        api.other_teacher.post(
            "/api/tasks/lesson-plan-suggestion", json=payload
        ).status_code
        == 404
    )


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


async def test_owner_can_soft_delete_eligible_preparation_task(api: ApiActors) -> None:
    course = create_course(api.teacher)
    created = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
    task_id = UUID(created.json()["id"])
    async with get_sessionmaker()() as session:
        stored = await session.get(Task, task_id)
        assert stored is not None
        stored.status = "completed"
        await session.commit()

    response = api.teacher.delete(f"/api/tasks/{task_id}")

    assert response.status_code == 200, response.text
    assert response.json()["prior_status"] == "completed"
    assert api.teacher.get(f"/api/tasks/{task_id}").status_code == 404
    assert api.teacher.get("/api/tasks").json() == []
    assert api.other_teacher.delete(f"/api/tasks/{task_id}").status_code == 404
    assert api.teacher.delete(f"/api/tasks/{task_id}").status_code == 404
    deletions = api.teacher.get(
        "/api/tasks/deletions", params={"course_id": str(course.id)}
    )
    assert deletions.status_code == 200, deletions.text
    assert [row["task_id"] for row in deletions.json()] == [str(task_id)]


async def test_task_soft_delete_enforces_state_type_owner_and_csrf(
    api: ApiActors,
) -> None:
    course = create_course(api.teacher)
    created = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
    task_id = UUID(created.json()["id"])

    assert api.teacher.delete(f"/api/tasks/{task_id}").status_code == 409
    assert api.other_teacher.delete(f"/api/tasks/{task_id}").status_code == 404

    async with get_sessionmaker()() as session:
        stored = await session.get(Task, task_id)
        assert stored is not None
        stored.status = "failed"
        stored.task_type = "teacher_exercise"
        await session.commit()
    assert api.teacher.delete(f"/api/tasks/{task_id}").status_code == 409

    csrf = api.teacher.headers.pop("X-CSRF-Token")
    try:
        assert api.teacher.delete(f"/api/tasks/{task_id}").status_code == 403
    finally:
        api.teacher.headers["X-CSRF-Token"] = csrf


async def test_owner_can_idempotently_resume_needs_attention_with_feedback(
    api: ApiActors,
) -> None:
    course = create_course(api.teacher)
    created = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
    task_id = UUID(created.json()["id"])
    async with get_sessionmaker()() as session:
        task = await session.get(Task, task_id)
        assert task is not None
        task.status = "needs_attention"
        await session.commit()

    headers = {"Idempotency-Key": "manual-review-1"}
    payload = {"feedback": "  Check the source citations and retry.  "}
    first = api.teacher.post(
        f"/api/tasks/{task_id}/resume", json=payload, headers=headers
    )
    replay = api.teacher.post(
        f"/api/tasks/{task_id}/resume", json=payload, headers=headers
    )

    assert first.status_code == 202, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == first.json()["id"]
    assert first.json()["feedback"] == "Check the source citations and retry."
    assert (
        api.other_teacher.post(
            f"/api/tasks/{task_id}/resume",
            json={"feedback": "try again"},
            headers={"Idempotency-Key": "other-user"},
        ).status_code
        == 404
    )
    conflict = api.teacher.post(
        f"/api/tasks/{task_id}/resume",
        json={"feedback": "different"},
        headers=headers,
    )
    assert conflict.status_code == 409
    async with get_sessionmaker()() as session:
        outboxes = list(
            await session.scalars(
                select(ManualReviewResumeOutbox).where(
                    ManualReviewResumeOutbox.task_id == task_id
                )
            )
        )
        stored_task = await session.get(Task, task_id)
    assert len(outboxes) == 1
    assert outboxes[0].status == "pending"
    assert stored_task is not None and stored_task.status == "queued"


async def test_student_can_idempotently_submit_current_wrong_book_selection(
    api: ApiActors,
) -> None:
    student_id = UUID(api.student.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(session, student_id=student_id)
        stored = await session.get(Task, task.id)
        assert stored is not None
        stored.status = "waiting_approval"
        session.add(
            TaskDelivery(
                delivery_id=uuid4(),
                task_id=task.id,
                status="completed",
                result={
                    "status": "waiting_approval",
                    "waiting_reason": "wrong_book_selection_required",
                    "action_context": {
                        "wrong_question_ids": [str(OBJECTIVE_EXERCISE_ID)]
                    },
                },
                completed_at=datetime.now(UTC),
            )
        )
        await session.commit()

    endpoint = f"/api/tasks/{task.id}/wrong-book-selection"
    headers = {"Idempotency-Key": "wrong-book-1"}
    payload = {"selection": "all", "selected_wrong_question_ids": []}
    first = api.student.post(endpoint, json=payload, headers=headers)
    replay = api.student.post(endpoint, json=payload, headers=headers)

    assert first.status_code == 202, first.text
    assert replay.status_code == 200, replay.text
    assert first.json()["selected_wrong_question_ids"] == [str(OBJECTIVE_EXERCISE_ID)]
    assert replay.json()["id"] == first.json()["id"]
    assert (
        api.other_student.post(endpoint, json=payload, headers=headers).status_code
        == 404
    )
    async with get_sessionmaker()() as session:
        rows = list(
            await session.scalars(
                select(WrongBookSelectionOutbox).where(
                    WrongBookSelectionOutbox.task_id == task.id
                )
            )
        )
    assert len(rows) == 1


async def test_needs_attention_detail_exposes_latest_llm_diagnostics(
    api: ApiActors,
) -> None:
    course = create_course(api.teacher)
    created = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
    task_id = UUID(created.json()["id"])
    draft = {
        "audience": "teacher",
        "title": "牛顿第二定律教学设计",
        "objectives": ["解释力、质量与加速度的关系"],
        "lesson": {
            "sections": [
                {
                    "heading": "概念讲解",
                    "body": "结合实例讲解 F=ma。",
                    "objectives": ["解释力、质量与加速度的关系"],
                    "citations": ["course-1"],
                }
            ]
        },
        "slides": [
            {
                "title": "公式与含义",
                "bullets": ["F=ma"],
                "speaker_notes": "引导学生比较不同质量物体。",
                "lesson_section": "概念讲解",
                "citations": ["course-1"],
            }
        ],
        "citations": [{"id": "course-1", "source": "课程资料", "locator": "第 2 页"}],
    }
    async with get_sessionmaker()() as session:
        task = await session.get(Task, task_id)
        assert task is not None
        task.status = "needs_attention"
        task.error = "草稿质量检查未通过：部分课程章节没有对应幻灯片。"
        session.add(
            TaskDelivery(
                delivery_id=uuid4(),
                task_id=task_id,
                status="completed",
                result={
                    "status": "needs_attention",
                    "quality_attempts": 2,
                    "quality_issues": ["lesson_section_without_slide"],
                    "attention_summary": task.error,
                    "draft_content": draft,
                },
            )
        )
        await session.commit()

    response = api.teacher.get(f"/api/tasks/{task_id}")

    assert response.status_code == 200, response.text
    attention = response.json()["attention"]
    assert attention["stage"] == "草稿质量检查"
    assert attention["llm_invoked"] is True
    assert attention["llm_attempts"] == 2
    assert attention["quality_issues"] == ["lesson_section_without_slide"]
    assert attention["summary"].startswith("草稿质量检查未通过")
    assert attention["draft"]["title"] == "牛顿第二定律教学设计"


def test_manual_resume_validates_state_feedback_and_csrf(api: ApiActors) -> None:
    course = create_course(api.teacher)
    created = api.teacher.post("/api/tasks", json=_teacher_payload(course.id))
    task_id = created.json()["id"]
    headers = {"Idempotency-Key": "manual-review-invalid"}

    assert (
        api.teacher.post(
            f"/api/tasks/{task_id}/resume",
            json={"feedback": "retry"},
            headers=headers,
        ).status_code
        == 409
    )
    assert (
        api.teacher.post(
            f"/api/tasks/{task_id}/resume",
            json={"feedback": "   "},
            headers=headers,
        ).status_code
        == 422
    )
    csrf = api.teacher.headers.pop("X-CSRF-Token")
    try:
        assert (
            api.teacher.post(
                f"/api/tasks/{task_id}/resume",
                json={"feedback": "retry"},
                headers=headers,
            ).status_code
            == 403
        )
    finally:
        api.teacher.headers["X-CSRF-Token"] = csrf
