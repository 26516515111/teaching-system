"""Current-Episode-only profile candidate validation and deterministic merge."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from teaching_learning.memory.schemas import EvidenceItem, ProfileLabel
from teaching_learning.memory.semantic_registry import SEMANTIC_REGISTRY


class PreferenceCandidateValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str
    support_type: Literal["support", "conflict"]
    evidence_ids: list[str] = Field(min_length=1)
    reason: str


class PreferenceCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semantic_key: str
    candidate_value: list[PreferenceCandidateValue] = Field(min_length=1)
    recommended_value: str | None = None
    requires_user_confirmation: bool


class ProfileConsolidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["add", "update", "noop", "validate"]
    candidates: list[PreferenceCandidate]
    reason: str


@dataclass(frozen=True)
class ConsolidationSource:
    task_id: UUID
    feedback_created_at: datetime
    eligible_evidence: list[EvidenceItem]
    source_episode_ref: str


def apply_candidate(
    current: ProfileLabel | None,
    candidate: PreferenceCandidate,
    *,
    source: ConsolidationSource,
    profile_revision: int,
) -> ProfileLabel | None:
    definition = SEMANTIC_REGISTRY.get(candidate.semantic_key)
    if definition is None or candidate.requires_user_confirmation:
        return None
    if current is not None and current.pinned:
        return None
    values = [
        item for item in candidate.candidate_value if item.value in definition.values
    ]
    evidence_ids = {item.evidence_id for item in source.eligible_evidence}
    if not values or any(not set(item.evidence_ids) <= evidence_ids for item in values):
        return None
    value = candidate.recommended_value
    if value is None or value not in {item.value for item in values}:
        return None
    if current is None:
        if any(item.support_type == "conflict" for item in values):
            return None
        return ProfileLabel(
            semantic_key=candidate.semantic_key,
            value=value,
            scope=next(iter(definition.scopes)),
            origin="inferred",
            profile_revision=profile_revision,
            preference_weight=0.5,
            confidence=0.55,
            support_count=1,
            contradiction_count=0,
            last_confirmed_at=source.feedback_created_at,
            last_source_task_id=source.task_id,
            source_episode_refs=[source.source_episode_ref],
        )
    conflicts = any(
        item.value != current.value or item.support_type == "conflict"
        for item in values
    )
    refs = [*current.source_episode_refs, source.source_episode_ref][-20:]
    if conflicts:
        return current.model_copy(
            update={
                "profile_revision": profile_revision,
                "contradiction_count": current.contradiction_count + 1,
                "confidence": max(0.0, current.confidence - 0.05),
                "last_source_task_id": source.task_id,
                "source_episode_refs": refs,
            }
        )
    supports = any(
        item.value == current.value and item.support_type == "support"
        for item in values
    )
    if not supports:
        return None
    return current.model_copy(
        update={
            "profile_revision": profile_revision,
            "preference_weight": min(1.0, current.preference_weight + 0.05),
            "confidence": min(1.0, current.confidence + 0.05),
            "support_count": current.support_count + 1,
            "last_confirmed_at": source.feedback_created_at,
            "last_source_task_id": source.task_id,
            "source_episode_refs": refs,
        }
    )
