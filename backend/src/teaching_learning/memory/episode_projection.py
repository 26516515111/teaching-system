"""Deterministic whitelist projection from business facts to an Episode."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid5

from teaching_learning.db import utc_now
from teaching_learning.memory.schemas import CheckpointRef, Episode, EvidenceItem
from teaching_learning.memory.scope import MemoryScope

EPISODE_NAMESPACE_UUID = UUID("a73f7fd5-7345-4cf8-8414-ec2145587cf8")


def episode_id(task_id: UUID, branch_id: UUID) -> UUID:
    return uuid5(EPISODE_NAMESPACE_UUID, f"{task_id}:{branch_id}")


@dataclass(frozen=True)
class EpisodeFacts:
    scope: MemoryScope
    task_id: UUID
    branch_id: UUID
    task_type: str
    intent: str
    constraints: list[str]
    interventions: list[dict[str, object]]
    eligible_evidence: list[EvidenceItem]
    outcome: Literal["completed", "failed", "needs_attention", "cancelled"]
    outcome_summary: str
    feedback: Literal["positive", "negative"] | None
    feedback_id: UUID | None
    salience: float
    checkpoint_refs: dict[str, CheckpointRef | None]
    projection_revision: int
    occurred_at: datetime


class EpisodeProjection:
    def build(self, facts: EpisodeFacts) -> Episode:
        return Episode(
            episode_id=episode_id(facts.task_id, facts.branch_id),
            task_id=facts.task_id,
            branch_id=facts.branch_id,
            user_id=facts.scope.user_id,
            task_type=facts.task_type,
            intent=facts.intent,
            constraints=facts.constraints,
            interventions=facts.interventions,
            evidence=facts.eligible_evidence,
            outcome=facts.outcome,
            outcome_summary=facts.outcome_summary,
            feedback=facts.feedback,
            feedback_id=facts.feedback_id,
            salience=facts.salience,
            checkpoint_refs=facts.checkpoint_refs,
            projection_revision=facts.projection_revision,
            episode_status="ready",
            episode_generated_at=utc_now(),
            eligible_for_profile_update=facts.feedback == "positive",
            task_archived=False,
            occurred_at=facts.occurred_at,
        )
