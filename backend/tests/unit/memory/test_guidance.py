from uuid import uuid4

import pytest

from teaching_learning.memory.guidance import CritiqueRef, build_guidance_candidate


def test_new_guidance_starts_as_candidate_and_requires_validation() -> None:
    refs = [CritiqueRef(str(index), uuid4(), uuid4()) for index in range(3)]
    guidance = build_guidance_candidate(
        guidance_key="lesson_plan.allocate_time_first",
        task_type="lesson_plan",
        rule="生成活动前先分配时间预算",
        critique_refs=refs,
    )
    assert guidance.status == "candidate"
    with pytest.raises(ValueError, match="guidance_validation_required"):
        guidance.activate(None)


def test_guidance_requires_three_independent_tasks() -> None:
    task_id = uuid4()
    refs = [CritiqueRef(str(index), uuid4(), task_id) for index in range(3)]
    with pytest.raises(
        ValueError, match="guidance_requires_three_independent_critiques"
    ):
        build_guidance_candidate(
            guidance_key="key", task_type="lesson_plan", rule="rule", critique_refs=refs
        )
