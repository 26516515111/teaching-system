from __future__ import annotations

from contextlib import ExitStack
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.main import app
from teaching_learning.memory.models import MemoryWorkOutbox, TaskFeedback
from teaching_learning.tasks.models import TaskDelivery
from tests.factories import register_and_login


@pytest_asyncio.fixture(autouse=True)
async def clean_memory_api_tables():
    async with get_engine().begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE memory_work_outbox, task_feedback, "
                "task_deliveries, task_progress_events, task_dispatch_outbox, "
                "task_branches, tasks, courses, refresh_tokens, users CASCADE"
            )
        )
    yield
    async with get_engine().begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE memory_work_outbox, task_feedback, "
                "task_deliveries, task_progress_events, task_dispatch_outbox, "
                "task_branches, tasks, courses, refresh_tokens, users CASCADE"
            )
        )


def test_memory_health_reports_disabled_without_opening_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from teaching_learning.config import Settings

    monkeypatch.setattr(
        "teaching_learning.main.get_settings",
        lambda: Settings(
            app_secret_key="memory-health-test",
            database_url="postgresql+psycopg://u:p@localhost/db",
            redis_url="redis://localhost:6393/0",
            memory_enabled=False,
        ),
    )
    response = TestClient(app).get("/api/health/memory")
    assert response.status_code == 200
    assert response.json()["status"] == "disabled"


class _FakeStore:
    async def aput(self, namespace, key, value, index=None):
        self.value = value

    async def aget(self, namespace, key):
        return type("Item", (), {"value": getattr(self, "value", None)})()

    async def asearch(self, namespace, query=None, limit=1):
        return [object()]

    async def adelete(self, namespace, key):
        return None


class _FakeSaver:
    async def aget_tuple(self, config):
        return None


class _FakeOpened:
    store = _FakeStore()
    saver = _FakeSaver()


class _FakeBackend:
    async def __aenter__(self):
        return _FakeOpened()

    async def __aexit__(self, *args):
        return None

    def open(self, setup=False):
        return self


def test_memory_health_enabled_uses_public_probe_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from teaching_learning.config import Settings

    monkeypatch.setattr(
        "teaching_learning.main.get_settings",
        lambda: Settings(
            app_secret_key="memory-health-test",
            database_url="postgresql+psycopg://u:p@localhost/db",
            redis_url="redis://localhost:6393/0",
            memory_enabled=True,
        ),
    )
    monkeypatch.setattr(
        "teaching_learning.main.build_memory_backend", lambda settings: _FakeBackend()
    )
    response = TestClient(app).get("/api/health/memory")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "store": "ok",
        "saver": "ok",
        "vector": "ok",
    }


@pytest.mark.asyncio
async def test_feedback_api_positive_and_negative_outbox_rules() -> None:
    with ExitStack() as stack:
        client = stack.enter_context(TestClient(app))
        register_and_login(client, identity=f"feedback_{uuid4().hex[:8]}")
        user_id = UUID(client.get("/api/auth/me").json()["id"])
        async with get_sessionmaker()() as session:
            from teaching_learning.assessments.models import Task
            from teaching_learning.identity.models import UserRole
            from teaching_learning.memory.models import TaskBranch

            task = Task(
                student_id=user_id,
                owner_id=user_id,
                owner_role=UserRole.STUDENT,
                status="completed",
                task_type="student_review",
                thread_id=f"feedback-{uuid4().hex}",
            )
            session.add(task)
            await session.flush()
            branch = TaskBranch(
                task_id=task.id,
                branch_no=1,
                reason="initial",
                status="completed",
                runtime_revision="workflow-v2",
                created_by_id=user_id,
            )
            session.add(branch)
            await session.flush()
            task.active_branch_id = branch.id
            session.add(
                TaskDelivery(
                    delivery_id=uuid4(),
                    task_id=task.id,
                    status="completed",
                    result={"status": "completed", "version_id": "v1"},
                )
            )
            await session.commit()
            task_id = task.id

        endpoint = f"/api/tasks/{task_id}/feedback"
        positive = client.post(
            endpoint,
            json={"rating": "positive"},
            headers={"Idempotency-Key": "positive-1"},
        )
        replay = client.post(
            endpoint,
            json={"rating": "positive"},
            headers={"Idempotency-Key": "positive-1"},
        )
        repeated_click = client.post(
            endpoint,
            json={"rating": "positive"},
            headers={"Idempotency-Key": "positive-2"},
        )
        changed_rating = client.post(
            endpoint,
            json={"rating": "negative"},
            headers={"Idempotency-Key": "positive-3"},
        )
        assert positive.status_code == 201
        assert replay.status_code == 201
        assert replay.json()["id"] == positive.json()["id"]
        assert repeated_click.status_code == 201
        assert repeated_click.json()["id"] == positive.json()["id"]
        assert changed_rating.status_code == 409

        async with get_sessionmaker()() as session:
            rows = list(await session.scalars(select(MemoryWorkOutbox)))
            assert len(rows) == 2
            assert {row.kind for row in rows} == {
                "episode_project",
                "profile_consolidate",
            }
            feedback = await session.get(TaskFeedback, UUID(positive.json()["id"]))
            assert feedback is not None

            negative_task = Task(
                student_id=user_id,
                owner_id=user_id,
                owner_role=UserRole.STUDENT,
                status="completed",
                task_type="student_review",
                thread_id=f"negative-{uuid4().hex}",
            )
            session.add(negative_task)
            await session.flush()
            negative_branch = TaskBranch(
                task_id=negative_task.id,
                branch_no=1,
                reason="initial",
                status="completed",
                runtime_revision="workflow-v2",
                created_by_id=user_id,
            )
            session.add(negative_branch)
            await session.flush()
            negative_task.active_branch_id = negative_branch.id
            session.add(
                TaskDelivery(
                    delivery_id=uuid4(),
                    task_id=negative_task.id,
                    status="completed",
                    result={"status": "completed", "version_id": "v2"},
                )
            )
            await session.commit()
            negative_task_id = negative_task.id

        negative = client.post(
            f"/api/tasks/{negative_task_id}/feedback",
            json={"rating": "negative"},
            headers={"Idempotency-Key": "negative-1"},
        )
        assert negative.status_code == 201
        async with get_sessionmaker()() as session:
            negative_rows = list(
                await session.scalars(
                    select(MemoryWorkOutbox).where(
                        MemoryWorkOutbox.task_id == negative_task_id
                    )
                )
            )
        assert [row.kind for row in negative_rows] == ["episode_project"]
