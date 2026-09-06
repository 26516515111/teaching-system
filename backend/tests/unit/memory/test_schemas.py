import pytest
from pydantic import ValidationError

from teaching_learning.memory.schemas import ProfileLabel, SemanticSnapshot


def _label(**overrides: object) -> ProfileLabel:
    values = {
        "semantic_key": "output.lesson_plan.verbosity",
        "value": "concise",
        "scope": "lesson_plan",
        "origin": "inferred",
        "profile_revision": 1,
        "preference_weight": 0.5,
        "confidence": 0.55,
        "support_count": 1,
        "contradiction_count": 0,
        "source_episode_refs": ["episode-1"],
    }
    values.update(overrides)
    return ProfileLabel.model_validate(values)


def test_profile_label_separates_weight_confidence_and_support() -> None:
    label = _label()
    assert (label.preference_weight, label.confidence, label.support_count) == (
        0.5,
        0.55,
        1,
    )


def test_profile_label_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        _label(tenant_id="untrusted")


def test_snapshot_hash_is_order_independent() -> None:
    first = _label()
    second = _label(
        semantic_key="output.exercise.difficulty",
        value="medium",
        scope="teacher_exercise",
    )
    assert SemanticSnapshot.build(1, [first, second]).snapshot_hash == (
        SemanticSnapshot.build(1, [second, first]).snapshot_hash
    )
