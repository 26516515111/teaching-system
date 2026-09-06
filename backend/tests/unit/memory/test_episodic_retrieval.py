from uuid import uuid4

import pytest

from teaching_learning.memory.episodic import EpisodicMemory
from teaching_learning.memory.schemas import EpisodeQuery, MemoryScope


class _Item:
    def __init__(self, value: dict[str, object], score: float) -> None:
        self.value = value
        self.score = score


class _Store:
    def __init__(self, items: list[_Item]) -> None:
        self.items = items
        self.namespace: tuple[str, ...] | None = None
        self.filter: dict[str, object] | None = None

    async def asearch(
        self,
        namespace,
        *,
        query=None,
        filter=None,
        limit=10,
        offset=0,
        refresh_ttl=None,
    ):
        self.namespace = namespace
        self.filter = filter
        return self.items[:limit]


def _episode(
    *, scope: MemoryScope, status: str = "ready", archived: bool = False
) -> dict[str, object]:
    task_id = uuid4()
    branch_id = uuid4()
    return {
        "episode_id": uuid4(), "task_id": task_id, "branch_id": branch_id,
        "user_id": scope.user_id, "task_type": "lesson_plan", "intent": "lesson",
        "constraints": [], "interventions": [], "evidence": [], "outcome": "completed",
        "outcome_summary": "concise lesson",
        "feedback": "positive",
        "feedback_id": None,
        "salience": 0.8, "checkpoint_refs": {}, "projection_revision": 1,
        "episode_status": status, "episode_generated_at": "2026-01-01T00:00:00Z",
        "eligible_for_profile_update": True, "task_archived": archived,
        "occurred_at": "2026-01-01T00:00:00Z",
    }


@pytest.mark.asyncio
async def test_retrieval_filters_threshold_and_archived_items() -> None:
    scope = MemoryScope(tenant_id=uuid4(), user_id=uuid4())
    store = _Store([
        _Item(_episode(scope=scope), 0.9),
        _Item(_episode(scope=scope, archived=True), 0.99),
        _Item(_episode(scope=scope, status="pending"), 0.99),
        _Item(_episode(scope=scope), 0.2),
    ])
    result = await EpisodicMemory(store).search(
        EpisodeQuery(
            scope=scope,
            task_type="lesson_plan",
            text="lesson",
            limit=3,
            relevance_threshold=0.72,
        )
    )
    assert len(result) == 1
    assert result[0].relevance == 0.9
    assert store.filter == {"episode_status": "ready", "task_archived": False}
    assert store.namespace[-2:] == (str(scope.user_id), "lesson_plan")
