from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentVersion  # noqa: F401
from teaching_learning.assessments.models import Task
from teaching_learning.courses.models import Course  # noqa: F401
from teaching_learning.identity.models import User, UserRole
from teaching_learning.memory.models import MemoryWorkOutbox
from teaching_learning.memory.namespaces import MemoryNamespace
from teaching_learning.memory.retention import MemoryRetention, RetentionPolicy
from teaching_learning.memory.schemas import Episode, ProfileSuppression
from teaching_learning.memory.scope import MemoryScope


@dataclass
class Item:
    key: str
    value: dict[str, object]


class FakeStore:
    def __init__(self) -> None:
        self.items: dict[tuple[str, ...], dict[str, Item]] = {}

    async def asearch(self, namespace, query=None, limit=100, offset=0):
        return list(self.items.get(namespace, {}).values())[offset : offset + limit]

    async def aput(self, namespace, key, value, index=None):
        self.items.setdefault(namespace, {})[key] = Item(key, value)

    async def adelete(self, namespace, key):
        self.items.get(namespace, {}).pop(key, None)


@dataclass
class Snapshot:
    metadata: dict[str, object]
    checkpoint: dict[str, object]


class FakeSaver:
    def __init__(self, snapshots: dict[str, list[Snapshot]]) -> None:
        self.snapshots = snapshots
        self.deleted: list[str] = []

    async def alist(self, config):
        for item in self.snapshots.get(config["configurable"]["thread_id"], []):
            yield item

    async def adelete_thread(self, thread_id):
        self.deleted.append(thread_id)
        self.snapshots.pop(thread_id, None)

    async def aget_tuple(self, config):
        values = self.snapshots.get(config["configurable"]["thread_id"], [])
        return values[0] if values else None


@pytest.mark.asyncio
async def test_retention_archives_deleted_episode_and_keeps_named_thread(
    db_session: AsyncSession,
) -> None:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"retention_{uuid4().hex[:14]}",
        password_digest="digest",
        role=UserRole.STUDENT,
        display_name="Retention User",
    )
    db_session.add(user)
    await db_session.flush()
    old_task = Task(
        student_id=user.id,
        owner_id=user.id,
        owner_role=UserRole.STUDENT,
        status="completed",
        task_type="student_review",
        thread_id=f"old-{uuid4().hex}",
        deleted_at=datetime.now(UTC) - timedelta(days=10),
        deleted_by_id=user.id,
    )
    named_task = Task(
        student_id=user.id,
        owner_id=user.id,
        owner_role=UserRole.STUDENT,
        status="completed",
        task_type="student_review",
        thread_id=f"named-{uuid4().hex}",
        deleted_at=datetime.now(UTC) - timedelta(days=10),
        deleted_by_id=user.id,
    )
    db_session.add_all([old_task, named_task])
    await db_session.commit()
    scope = MemoryScope(tenant_id=user.tenant_id, user_id=user.id)
    namespaces = MemoryNamespace()
    store = FakeStore()
    episode = Episode(
        episode_id=uuid4(),
        task_id=old_task.id,
        branch_id=uuid4(),
        user_id=user.id,
        task_type="student_review",
        intent="review",
        constraints=[],
        interventions=[],
        evidence=[],
        outcome="completed",
        outcome_summary="done",
        feedback=None,
        salience=0.5,
        checkpoint_refs={},
        projection_revision=1,
        episode_status="ready",
        episode_generated_at=datetime.now(UTC),
        occurred_at=datetime.now(UTC),
    )
    episode_ns = namespaces.episodes(scope=scope, task_type="student_review")
    profile_ns = namespaces.user_profile(scope=scope)
    await store.aput(
        episode_ns,
        f"episode:{episode.episode_id}",
        episode.model_dump(mode="json"),
    )
    suppression = ProfileSuppression(
        semantic_key="output.lesson_plan.verbosity",
        reason="user_deleted",
        expires_at=datetime.now(UTC) - timedelta(days=1),
    )
    await store.aput(
        profile_ns,
        "suppression:output.lesson_plan.verbosity",
        suppression.model_dump(mode="json"),
    )
    old_ts = (datetime.now(UTC) - timedelta(days=100)).isoformat()
    saver = FakeSaver(
        {
            old_task.thread_id: [Snapshot({}, {"ts": old_ts})],
            named_task.thread_id: [
                Snapshot({"checkpoint_name": "keep"}, {"ts": old_ts})
            ],
        }
    )
    result = await MemoryRetention(
        store=store, saver=saver, session=db_session
    ).cleanup(
        scope=scope,
        policy=RetentionPolicy(ordinary_checkpoint_days=90),
    )

    assert result.archived_episodes == 1
    assert result.deleted_suppressions == 1
    assert old_task.thread_id in saver.deleted
    assert named_task.thread_id not in saver.deleted
    archived = store.items[episode_ns][f"episode:{episode.episode_id}"].value
    assert archived["task_archived"] is True


@pytest.mark.asyncio
async def test_erase_user_deletes_store_threads_and_orm_coordination(
    db_session: AsyncSession,
) -> None:
    user = User(
        email=f"{uuid4().hex}@example.test",
        username=f"erase_{uuid4().hex[:14]}",
        password_digest="digest",
        role=UserRole.STUDENT,
        display_name="Erase User",
    )
    db_session.add(user)
    await db_session.flush()
    task = Task(
        student_id=user.id,
        owner_id=user.id,
        owner_role=UserRole.STUDENT,
        status="completed",
        task_type="student_review",
        thread_id=f"erase-{uuid4().hex}",
    )
    db_session.add(task)
    db_session.add(
        MemoryWorkOutbox(
            user_id=user.id,
            kind="episode_project",
            dedupe_key=f"erase:{uuid4()}",
        )
    )
    await db_session.commit()
    store = FakeStore()
    saver = FakeSaver(
        {
            task.thread_id: [
                Snapshot({}, {"ts": datetime.now(UTC).isoformat()})
            ]
        }
    )
    result = await MemoryRetention(
        store=store, saver=saver, session=db_session
    ).erase_user(scope=MemoryScope(tenant_id=user.tenant_id, user_id=user.id))
    assert result.completed is True
    assert saver.deleted == [task.thread_id]
    remaining = await db_session.scalar(
        select(func.count(MemoryWorkOutbox.id)).where(
            MemoryWorkOutbox.user_id == user.id
        )
    )
    assert remaining == 0
