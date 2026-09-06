from datetime import UTC, datetime
from uuid import uuid4

from teaching_learning.memory.episode_projection import EpisodeFacts, EpisodeProjection
from teaching_learning.memory.scope import MemoryScope


def test_episode_projection_is_deterministic_and_excludes_state() -> None:
    facts = EpisodeFacts(
        scope=MemoryScope(tenant_id=uuid4(), user_id=uuid4()),
        task_id=uuid4(),
        branch_id=uuid4(),
        task_type="lesson_plan",
        intent="prepare lesson",
        constraints=[],
        interventions=[],
        eligible_evidence=[],
        outcome="completed",
        outcome_summary="done",
        feedback=None,
        feedback_id=None,
        salience=0.5,
        checkpoint_refs={},
        projection_revision=1,
        occurred_at=datetime.now(UTC),
    )
    first, second = EpisodeProjection().build(facts), EpisodeProjection().build(facts)
    assert first.episode_id == second.episode_id
    payload = first.model_dump(mode="json")
    assert "full_state" not in payload
    assert "authenticated_profile" not in payload
