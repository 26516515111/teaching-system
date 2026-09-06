"""Critical route audit emission contracts."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

import teaching_learning.courses.router as course_router
import teaching_learning.identity.router as identity_router
import teaching_learning.knowledge.router as knowledge_router
import teaching_learning.tasks.router as task_router
from teaching_learning.courses.models import MembershipStatus
from teaching_learning.identity.service import SessionTokens
from teaching_learning.knowledge.models import DocumentState
from teaching_learning.tasks.schemas import TaskCreateRequest, TaskDeletionResponse


class _FakeResponse:
    """Minimal response stand-in recording cookie calls and status code."""

    def __init__(self) -> None:
        self.status_code = 200

    def set_cookie(self, *args: object, **kwargs: object) -> None:
        del args, kwargs

    def delete_cookie(self, *args: object, **kwargs: object) -> None:
        del args, kwargs


def _fake_settings() -> SimpleNamespace:
    return SimpleNamespace(
        app_environment="development",
        access_token_ttl_minutes=15,
        refresh_token_ttl_days=7,
        max_upload_bytes=10 * 1024 * 1024,
    )


async def _async(value: object) -> object:
    return value


async def test_task_creation_emits_safe_correlated_audit_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor_id = uuid4()
    task_id = uuid4()
    seen: list[dict[str, object]] = []

    async def fake_create_task(*args: object, **kwargs: object) -> object:
        del args, kwargs
        return SimpleNamespace(id=task_id)

    monkeypatch.setattr(task_router, "create_task", fake_create_task)
    monkeypatch.setattr(
        task_router, "emit_audit_event", lambda **event: seen.append(event)
    )
    monkeypatch.setattr(task_router, "get_request_id", lambda: "audit-request-17")
    request = TaskCreateRequest.model_validate(
        {
            "course_id": str(uuid4()),
            "task_type": "teacher_prep",
            "input": {"topic": "Vectors", "password": "not-for-audit"},
        }
    )

    result = await task_router.create_task_route(
        request,
        SimpleNamespace(),
        SimpleNamespace(id=actor_id),
        "csrf",
    )

    assert result.id == task_id  # type: ignore[attr-defined]
    assert seen == [
        {
            "action": "task.create",
            "outcome": "success",
            "actor_id": actor_id,
            "task_id": task_id,
            "request_id": "audit-request-17",
        }
    ]


async def test_task_deletion_emits_correlated_audit_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor_id = uuid4()
    task_id = uuid4()
    course_id = uuid4()
    seen: list[dict[str, object]] = []
    deleted = TaskDeletionResponse(
        task_id=task_id,
        course_id=course_id,
        task_type="teacher_prep",
        topic="Vectors",
        prior_status="completed",
        deleted_at=datetime.now(UTC),
        deleted_by_id=actor_id,
    )
    monkeypatch.setattr(
        task_router,
        "delete_owned_preparation_task",
        lambda *args, **kwargs: _async(deleted),
    )
    monkeypatch.setattr(
        task_router, "emit_audit_event", lambda **event: seen.append(event)
    )
    monkeypatch.setattr(task_router, "get_request_id", lambda: "delete-request-1")

    result = await task_router.delete_task_route(
        task_id,
        SimpleNamespace(),
        SimpleNamespace(id=actor_id),
        "csrf",
    )

    assert result == deleted
    assert seen == [
        {
            "action": "task.delete",
            "outcome": "success",
            "actor_id": actor_id,
            "task_id": task_id,
            "request_id": "delete-request-1",
            "details": {
                "course_id": str(course_id),
                "prior_status": "completed",
            },
        }
    ]


async def test_login_emits_audit_event_with_user_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor_id = uuid4()
    seen: list[dict[str, object]] = []

    async def fake_authenticate(*args: object, **kwargs: object) -> object:
        del args, kwargs
        return SimpleNamespace(id=actor_id, role=SimpleNamespace(value="teacher"))

    async def fake_create_session(*args: object, **kwargs: object) -> SessionTokens:
        del args, kwargs
        return SessionTokens(access_token="access", refresh_token="refresh")

    monkeypatch.setattr(identity_router, "authenticate_user", fake_authenticate)
    monkeypatch.setattr(identity_router, "create_session", fake_create_session)
    monkeypatch.setattr(identity_router, "new_random_token", lambda: "csrf")
    monkeypatch.setattr(
        identity_router, "emit_audit_event", lambda **event: seen.append(event)
    )
    monkeypatch.setattr(identity_router, "get_request_id", lambda: "login-request-1")
    monkeypatch.setattr(identity_router, "get_settings", lambda: _fake_settings())

    await identity_router.login(
        SimpleNamespace(login="mvp_teacher", password="TeacherMvp!2026"),
        _FakeResponse(),
        SimpleNamespace(),
    )

    assert seen == [
        {
            "action": "auth.login",
            "outcome": "success",
            "actor_id": actor_id,
            "request_id": "login-request-1",
        }
    ]


async def test_course_join_emits_audit_event_with_course_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor_id = uuid4()
    course_id = uuid4()
    membership_id = uuid4()
    seen: list[dict[str, object]] = []

    monkeypatch.setattr(course_router, "require_student", lambda _user: None)
    monkeypatch.setattr(
        course_router,
        "join_course",
        lambda _session, _user, _code: _async(
            SimpleNamespace(
                created=True,
                membership=SimpleNamespace(
                    id=membership_id,
                    course_id=course_id,
                    student_id=actor_id,
                    status=MembershipStatus.ACTIVE,
                ),
            )
        ),
    )
    monkeypatch.setattr(
        course_router, "emit_audit_event", lambda **event: seen.append(event)
    )
    monkeypatch.setattr(course_router, "get_request_id", lambda: "join-request-1")

    await course_router.join(
        SimpleNamespace(invite_code="TEACHING-MVP-2026"),
        _FakeResponse(),
        SimpleNamespace(),
        SimpleNamespace(id=actor_id, role=SimpleNamespace(value="student")),
        "csrf",
    )

    assert seen == [
        {
            "action": "course.join",
            "outcome": "success",
            "actor_id": actor_id,
            "request_id": "join-request-1",
            "details": {"course_id": str(course_id), "created": True},
        }
    ]


async def test_document_upload_and_delete_emit_audit_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor_id = uuid4()
    course_id = uuid4()
    document_id = uuid4()
    seen: list[dict[str, object]] = []

    course = SimpleNamespace(id=course_id)
    now = datetime.now(UTC)
    document = SimpleNamespace(
        id=document_id,
        course_id=course_id,
        uploader_id=actor_id,
        original_filename="sample.pdf",
        mime_type="application/pdf",
        content_hash="abc123",
        state=DocumentState.READY,
        error_summary=None,
        created_at=now,
        updated_at=now,
    )

    class _FakeUploadFile:
        filename = "sample.pdf"
        content_type = "application/pdf"

        async def read(self, _limit: int) -> bytes:
            return b"%PDF-1.4 minimal"

    monkeypatch.setattr(knowledge_router, "get_course", lambda _s, _c: _async(course))
    monkeypatch.setattr(knowledge_router, "require_course_teacher", lambda _c, _u: None)
    monkeypatch.setattr(knowledge_router, "validate_upload", lambda *a, **k: None)
    monkeypatch.setattr(
        knowledge_router,
        "create_document",
        lambda *a, **k: _async(document),
    )
    monkeypatch.setattr(
        knowledge_router, "emit_audit_event", lambda **event: seen.append(event)
    )
    monkeypatch.setattr(knowledge_router, "get_request_id", lambda: "upload-request-1")
    monkeypatch.setattr(knowledge_router, "get_settings", lambda: _fake_settings())

    upload_response = await knowledge_router.upload_document(
        course_id,
        SimpleNamespace(),
        SimpleNamespace(id=actor_id, role=SimpleNamespace(value="teacher")),
        "csrf",
        SimpleNamespace(),
        _FakeUploadFile(),  # type: ignore[arg-type]
    )
    assert upload_response.id == document_id

    monkeypatch.setattr(
        knowledge_router, "get_document", lambda _s, _c, _d: _async(document)
    )
    monkeypatch.setattr(
        knowledge_router, "delete_document", lambda *a, **k: _async(None)
    )
    monkeypatch.setattr(knowledge_router, "get_request_id", lambda: "delete-request-1")

    await knowledge_router.remove_document(
        course_id,
        document_id,
        SimpleNamespace(),
        SimpleNamespace(id=actor_id, role=SimpleNamespace(value="teacher")),
        "csrf",
        SimpleNamespace(),
    )

    assert seen == [
        {
            "action": "document.upload",
            "outcome": "success",
            "actor_id": actor_id,
            "request_id": "upload-request-1",
            "details": {"course_id": str(course_id), "document_id": str(document_id)},
        },
        {
            "action": "document.delete",
            "outcome": "success",
            "actor_id": actor_id,
            "request_id": "delete-request-1",
            "details": {"course_id": str(course_id), "document_id": str(document_id)},
        },
    ]
