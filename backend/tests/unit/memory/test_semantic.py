from uuid import uuid4

import pytest
from langgraph.store.memory import InMemoryStore

from teaching_learning.db import utc_now
from teaching_learning.memory.namespaces import MemoryNamespace
from teaching_learning.memory.schemas import ProfileLabel, ProfileManifest
from teaching_learning.memory.scope import MemoryScope
from teaching_learning.memory.semantic import SemanticMemory


def _label(key: str, value: str, scope: str) -> ProfileLabel:
    return ProfileLabel(
        semantic_key=key,
        value=value,
        scope=scope,
        origin="inferred",
        profile_revision=1,
        preference_weight=0.5,
        confidence=0.55,
        support_count=1,
        contradiction_count=0,
    )


@pytest.mark.asyncio
async def test_load_task_snapshot_filters_labels_by_scope() -> None:
    store = InMemoryStore()
    scope = MemoryScope(tenant_id=uuid4(), user_id=uuid4())
    namespace = MemoryNamespace().user_profile(scope=scope)
    labels = [
        _label("output.lesson_plan.verbosity", "concise", "lesson_plan"),
        _label("output.exercise.difficulty", "hard", "teacher_exercise"),
    ]
    manifest = ProfileManifest(
        active_revision=1,
        active_semantic_keys=[item.semantic_key for item in labels],
        content_hash="hash",
        updated_at=utc_now(),
    )
    await store.aput(namespace, "manifest", manifest.model_dump(mode="json"))
    for label in labels:
        await store.aput(
            namespace,
            f"version:1:label:{label.semantic_key}",
            label.model_dump(mode="json"),
        )

    snapshot = await SemanticMemory(store).load_task_snapshot(
        scope=scope, task_type="lesson_plan"
    )
    assert [item.semantic_key for item in snapshot.labels] == [
        "output.lesson_plan.verbosity"
    ]


@pytest.mark.asyncio
async def test_missing_manifest_returns_empty_snapshot() -> None:
    snapshot = await SemanticMemory(InMemoryStore()).load_task_snapshot(
        scope=MemoryScope(tenant_id=uuid4(), user_id=uuid4()),
        task_type="lesson_plan",
    )
    assert snapshot.profile_revision is None
    assert snapshot.labels == []
