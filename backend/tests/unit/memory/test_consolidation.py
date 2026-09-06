from datetime import UTC, datetime
from uuid import uuid4

from teaching_learning.memory.consolidation import (
    ConsolidationSource,
    PreferenceCandidate,
    PreferenceCandidateValue,
    apply_candidate,
)
from teaching_learning.memory.schemas import EvidenceItem, ProfileLabel


def test_conflicting_candidate_does_not_increment_support() -> None:
    current = ProfileLabel(
        semantic_key="output.lesson_plan.verbosity",
        value="concise",
        scope="lesson_plan",
        origin="inferred",
        profile_revision=1,
        preference_weight=0.5,
        confidence=0.55,
        support_count=3,
        contradiction_count=0,
    )
    candidate = PreferenceCandidate(
        semantic_key=current.semantic_key,
        candidate_value=[
            PreferenceCandidateValue(
                value="detailed",
                support_type="conflict",
                evidence_ids=["current_instruction"],
                reason="explicit current evidence",
            )
        ],
        recommended_value="detailed",
        requires_user_confirmation=False,
    )
    result = apply_candidate(
        current,
        candidate,
        source=ConsolidationSource(
            task_id=uuid4(),
            feedback_created_at=datetime.now(UTC),
            eligible_evidence=[
                EvidenceItem(
                    evidence_id="current_instruction",
                    type="user_instruction",
                    value="detailed",
                    eligible_for_consolidation=True,
                )
            ],
            source_episode_ref="episode-1",
        ),
        profile_revision=2,
    )
    assert result is not None
    assert result.value == "concise"
    assert result.support_count == 3
    assert result.contradiction_count == 1
    assert result.confidence < current.confidence
