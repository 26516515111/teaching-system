from uuid import uuid4

import pytest
from pydantic import ValidationError

from teaching_learning.memory.schemas import InstanceCritique


def test_critique_requires_evidence_for_observation() -> None:
    with pytest.raises(ValidationError):
        InstanceCritique.model_validate(
            {
                "critique_id": str(uuid4()),
                "episode_id": str(uuid4()),
                "branch_id": str(uuid4()),
                "node_key": "generate_activities",
                "critique_type": "constraint_violation",
                "observation": "too long",
                "root_cause_hypothesis": "no budget",
                "recommendation": "budget first",
                "evidence_refs": [],
                "confidence": 0.8,
                "severity": "medium",
                "generalization_candidate": True,
                "critic_model": "critic-v1",
                "critic_prompt_version": "v1",
                "status": "active",
            }
        )
