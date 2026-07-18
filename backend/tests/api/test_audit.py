"""Critical route audit emission contracts."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

import teaching_learning.tasks.router as task_router
from teaching_learning.tasks.schemas import TaskCreateRequest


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
