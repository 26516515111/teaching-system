import json
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from teaching_learning.approvals.models import (
    Approval,
    AuditEvent,
    ContentType,
    ResumeOutboxEvent,
)
from teaching_learning.approvals.service import create_content_version
from teaching_learning.assessments.models import Task
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import UserRole
from teaching_learning.main import app
from tests.factories import create_waiting_approval_task, register_and_login
from tests.support import ApiActors, TaskDto


@pytest_asyncio.fixture(autouse=True)
async def clean_approval_tables() -> AsyncIterator[None]:
    async def truncate_if_migrated() -> None:
        async with get_engine().begin() as connection:
            ready = await connection.scalar(
                text("SELECT to_regclass('public.approvals') IS NOT NULL")
            )
            if ready:
                await connection.execute(
                    text(
                        "TRUNCATE TABLE resume_outbox_events, audit_events, approvals, "
                        "content_versions, exercises, tasks, refresh_tokens, users "
                        "CASCADE"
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
        register_and_login(teacher, role="teacher", identity="approval_teacher")
        register_and_login(
            other_teacher, role="teacher", identity="approval_other_teacher"
        )
        register_and_login(student, identity="approval_student")
        register_and_login(other_student, identity="approval_other_student")
        yield ApiActors(teacher, other_teacher, student, other_student)


async def actor_id(client: TestClient) -> UUID:
    return UUID(client.get("/api/auth/me").json()["id"])


@pytest_asyncio.fixture
async def waiting_task(api: ApiActors) -> TaskDto:
    async with get_sessionmaker()() as session:
        return await create_waiting_approval_task(
            session, owner_id=await actor_id(api.student)
        )


def approval_payload(
    task: TaskDto,
    *,
    decision: str = "approved",
    feedback: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "version_id": str(task.version_id),
        "decision": decision,
    }
    if feedback is not None:
        payload["feedback"] = feedback
    return payload


@pytest.mark.parametrize("feedback", ["", "   "])
def test_rejection_requires_feedback(
    api: ApiActors, waiting_task: TaskDto, feedback: str
) -> None:
    response = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task, decision="rejected", feedback=feedback),
        headers={"Idempotency-Key": "reject-empty"},
    )
    assert response.status_code == 422


def test_non_owner_cannot_approve(api: ApiActors, waiting_task: TaskDto) -> None:
    for client in (api.other_student, api.teacher):
        response = client.post(
            f"/api/tasks/{waiting_task.id}/approval",
            json=approval_payload(waiting_task),
            headers={"Idempotency-Key": uuid4().hex},
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "task_not_found"


async def test_teacher_can_only_approve_their_teacher_task(api: ApiActors) -> None:
    async with get_sessionmaker()() as session:
        task = await create_waiting_approval_task(
            session,
            owner_id=await actor_id(api.teacher),
            owner_role=UserRole.TEACHER,
        )
    response = api.teacher.post(
        f"/api/tasks/{task.id}/approval",
        json=approval_payload(task),
        headers={"Idempotency-Key": "teacher-approval"},
    )
    assert response.status_code == 202, response.text
    async with get_sessionmaker()() as session:
        stored_task = await session.get(Task, task.id)
    assert stored_task is not None and stored_task.status == "queued"
    assert api.other_teacher.get(f"/api/tasks/{task.id}/approval").status_code == 404


def test_get_returns_only_current_version_and_existing_decision(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    before = api.student.get(f"/api/tasks/{waiting_task.id}/approval")
    assert before.status_code == 200, before.text
    assert before.json()["version"]["id"] == str(waiting_task.version_id)
    assert before.json()["version"]["content"]["audience"] == "student"
    assert before.json()["approval"] is None

    created = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task, decision="rejected", feedback="  revise  "),
        headers={"Idempotency-Key": "get-existing"},
    )
    assert created.status_code == 202, created.text
    after = api.student.get(f"/api/tasks/{waiting_task.id}/approval")
    assert after.status_code == 200
    assert after.json()["approval"]["id"] == created.json()["id"]
    assert after.json()["approval"]["feedback"] == "revise"


def test_same_and_different_key_exact_replays_return_same_evidence(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    payload = approval_payload(waiting_task)
    first = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=payload,
        headers={"Idempotency-Key": "approval-first"},
    )
    same_key = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=payload,
        headers={"Idempotency-Key": "approval-first"},
    )
    other_key = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=payload,
        headers={"Idempotency-Key": "approval-second"},
    )
    assert first.status_code == 202, first.text
    assert same_key.status_code == other_key.status_code == 200
    evidence = ("id", "audit_event_id", "outbox_event_id")
    assert {field: same_key.json()[field] for field in evidence} == {
        field: first.json()[field] for field in evidence
    }
    assert {field: other_key.json()[field] for field in evidence} == {
        field: first.json()[field] for field in evidence
    }


@pytest.mark.parametrize(
    ("key", "decision", "feedback"),
    [
        ("original", "rejected", "change it"),
        ("different", "rejected", "change it"),
        ("different", "approved", "new feedback"),
    ],
)
def test_conflicting_replay_returns_409_without_partial_writes(
    api: ApiActors,
    waiting_task: TaskDto,
    key: str,
    decision: str,
    feedback: str,
) -> None:
    first = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task),
        headers={"Idempotency-Key": "original"},
    )
    conflict = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task, decision=decision, feedback=feedback),
        headers={"Idempotency-Key": key},
    )
    assert first.status_code == 202
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "approval_payload_conflict"


async def test_one_decision_creates_exactly_one_atomic_record_set(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    for key in ("one", "two"):
        response = api.student.post(
            f"/api/tasks/{waiting_task.id}/approval",
            json=approval_payload(
                waiting_task,
                decision="rejected",
                feedback="private revision details",
            ),
            headers={"Idempotency-Key": key},
        )
        assert response.status_code in {200, 202}
    async with get_engine().connect() as connection:
        counts = [
            await connection.scalar(select(func.count(model.id)))
            for model in (Approval, AuditEvent, ResumeOutboxEvent)
        ]
        audit_metadata = await connection.scalar(select(AuditEvent.event_metadata))
        outbox_payload = await connection.scalar(select(ResumeOutboxEvent.payload))
    assert counts == [1, 1, 1]
    evidence = json.dumps(
        {"audit": audit_metadata, "outbox": outbox_payload}, sort_keys=True
    )
    assert "feedback" not in evidence
    assert "private revision details" not in evidence
    assert "Idempotency-Key" not in evidence


async def test_unknown_and_cross_task_versions_are_hidden(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    async with get_sessionmaker()() as session:
        other = await create_waiting_approval_task(
            session, owner_id=await actor_id(api.student)
        )
    for version_id, key in (
        (uuid4(), "unknown-version"),
        (other.version_id, "cross-task"),
    ):
        response = api.student.post(
            f"/api/tasks/{waiting_task.id}/approval",
            json={"version_id": str(version_id), "decision": "approved"},
            headers={"Idempotency-Key": key},
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "content_version_not_found"

    non_owner = api.other_student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(other),
        headers={"Idempotency-Key": "non-owner-cross-task"},
    )
    assert non_owner.status_code == 404
    assert non_owner.json()["detail"] == "task_not_found"


async def test_same_task_stale_version_is_a_conflict(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    assert waiting_task.version_id is not None
    async with get_sessionmaker()() as session:
        await create_content_version(
            session,
            task_id=waiting_task.id,
            content_type=ContentType.STUDENT_REVIEW,
            content={
                "audience": "student",
                "title": "New current version",
                "sections": [{"heading": "Update", "body": "Revised content."}],
            },
            parent_version_id=waiting_task.version_id,
        )
    stale = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task),
        headers={"Idempotency-Key": "same-task-stale"},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"] == "content_version_not_waiting_approval"


async def test_non_waiting_task_is_a_conflict(
    api: ApiActors, waiting_task: TaskDto
) -> None:

    async with get_sessionmaker()() as session:
        task = await session.get(Task, waiting_task.id)
        assert task is not None
        task.status = "draft"
        await session.commit()
    wrong_state = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task),
        headers={"Idempotency-Key": "wrong-state"},
    )
    assert wrong_state.status_code == 409
    assert wrong_state.json()["detail"] == "task_not_waiting_approval"


def test_approval_requires_csrf_and_bounded_idempotency_key(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    csrf = api.student.headers.pop("X-CSRF-Token")
    missing_csrf = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task),
        headers={"Idempotency-Key": "csrf"},
    )
    api.student.headers["X-CSRF-Token"] = csrf
    too_long = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task),
        headers={"Idempotency-Key": "x" * 129},
    )
    assert missing_csrf.status_code == 403
    assert too_long.status_code == 422


def test_client_cannot_supply_reviewer_audit_or_outbox_fields(
    api: ApiActors, waiting_task: TaskDto
) -> None:
    payload = approval_payload(waiting_task)
    payload.update(
        reviewer_id=str(uuid4()),
        audit_event_id=str(uuid4()),
        outbox_event_id=str(uuid4()),
    )
    response = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=payload,
        headers={"Idempotency-Key": "forbidden-fields"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("headers", "feedback"),
    [
        ({}, None),
        ({"Idempotency-Key": ""}, None),
        ({"Idempotency-Key": "   "}, None),
        ({"Idempotency-Key": "bounded-feedback"}, "x" * 4001),
    ],
)
def test_idempotency_key_and_feedback_are_bounded(
    api: ApiActors,
    waiting_task: TaskDto,
    headers: dict[str, str],
    feedback: str | None,
) -> None:
    response = api.student.post(
        f"/api/tasks/{waiting_task.id}/approval",
        json=approval_payload(waiting_task, feedback=feedback),
        headers=headers,
    )
    assert response.status_code == 422
