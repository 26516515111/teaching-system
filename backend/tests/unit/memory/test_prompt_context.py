from uuid import uuid4

from teaching_learning.memory.prompt_context import MemoryPromptContext
from teaching_learning.memory.schemas import (
    ProfileLabel,
    RetrievedEpisode,
    SemanticSnapshot,
)
from teaching_learning.memory.scope import MemoryScope


def test_prompt_context_prefers_task_input_and_respects_budget() -> None:
    snapshot = SemanticSnapshot.build(
        1,
        [
            ProfileLabel(
                semantic_key="output.lesson_plan.verbosity",
                value="concise",
                scope="lesson_plan",
                origin="inferred",
                profile_revision=1,
                preference_weight=0.5,
                confidence=0.55,
                support_count=1,
                contradiction_count=0,
            )
        ],
    )
    episode = RetrievedEpisode(
        episode_id=uuid4(),
        scope=MemoryScope(tenant_id=uuid4(), user_id=uuid4()),
        task_type="lesson_plan",
        summary="偏好简洁",
        episode_status="ready",
        relevance=0.8,
        recency=0.8,
        salience=0.8,
    )
    rendered = MemoryPromptContext(max_chars=200).render(
        task_input={"verbosity": "detailed"},
        snapshot=snapshot,
        episodes=[episode],
    )
    assert rendered.startswith("本次任务明确要求: verbosity=detailed")
    assert len(rendered) <= 200
