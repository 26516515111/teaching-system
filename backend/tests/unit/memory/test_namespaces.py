from uuid import uuid4

import pytest

from teaching_learning.memory.namespaces import MemoryNamespace
from teaching_learning.memory.scope import MemoryScope


def test_episode_namespace_is_server_scoped() -> None:
    tenant_id, user_id = uuid4(), uuid4()
    assert MemoryNamespace().episodes(
        scope=MemoryScope(tenant_id=tenant_id, user_id=user_id),
        task_type="lesson_plan",
    ) == (
        "memory",
        "episodic",
        "episodes",
        str(tenant_id),
        str(user_id),
        "lesson_plan",
    )


def test_namespace_rejects_unknown_task_type() -> None:
    with pytest.raises(ValueError, match="invalid_memory_task_type"):
        MemoryNamespace().episodes(
            scope=MemoryScope(tenant_id=uuid4(), user_id=uuid4()),
            task_type="../../other-user",
        )
