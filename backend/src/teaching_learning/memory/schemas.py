"""Strict persisted and workflow schemas for Agent Memory."""

from __future__ import annotations

import json
from datetime import datetime
from hashlib import sha256
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from teaching_learning.db import utc_now
from teaching_learning.memory.scope import MemoryScope


class StrictMemoryModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileLabel(StrictMemoryModel):
    schema_version: Literal[1] = 1
    semantic_key: str
    value: str
    scope: str
    origin: Literal["user_explicit", "inferred"]
    status: Literal["active", "disabled"] = "active"
    pinned: bool = False
    profile_revision: int = Field(ge=1)
    preference_weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    support_count: int = Field(ge=0)
    contradiction_count: int = Field(ge=0)
    last_confirmed_at: datetime | None = None
    last_source_task_id: UUID | None = None
    source_episode_refs: list[str] = Field(default_factory=list, max_length=20)


class ProfileManifest(StrictMemoryModel):
    schema_version: Literal[1] = 1
    active_revision: int = Field(ge=0)
    active_semantic_keys: list[str]
    content_hash: str
    updated_at: datetime

    @classmethod
    def from_labels(cls, revision: int, labels: list[ProfileLabel]) -> ProfileManifest:
        ordered = sorted(labels, key=lambda item: item.semantic_key)
        encoded = json.dumps(
            [item.model_dump(mode="json") for item in ordered],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return cls(
            active_revision=revision,
            active_semantic_keys=[item.semantic_key for item in ordered],
            content_hash=sha256(encoded.encode()).hexdigest(),
            updated_at=utc_now(),
        )


class ProfileSuppression(StrictMemoryModel):
    semantic_key: str
    reason: Literal["user_deleted"]
    expires_at: datetime


class UserProfileView(StrictMemoryModel):
    revision: int
    labels: list[ProfileLabel]
    content_hash: str

    @classmethod
    def empty(cls) -> UserProfileView:
        return cls(revision=0, labels=[], content_hash=sha256(b"[]").hexdigest())


class ProfileEditRequest(StrictMemoryModel):
    value: str
    enabled: bool = True
    pinned: bool = False


class SemanticSnapshot(StrictMemoryModel):
    schema_version: Literal[1] = 1
    profile_revision: int | None
    labels: list[ProfileLabel]
    guidance: list[dict[str, JsonValue]] = Field(default_factory=list)
    captured_at: datetime
    snapshot_hash: str
    degraded: bool = False

    @classmethod
    def empty(cls) -> SemanticSnapshot:
        return cls(
            profile_revision=None,
            labels=[],
            captured_at=utc_now(),
            snapshot_hash=sha256(b"[]").hexdigest(),
        )

    @classmethod
    def build(cls, revision: int, labels: list[ProfileLabel]) -> SemanticSnapshot:
        ordered = sorted(labels, key=lambda item: item.semantic_key)
        encoded = json.dumps(
            [item.model_dump(mode="json") for item in ordered],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return cls(
            profile_revision=revision,
            labels=ordered,
            captured_at=utc_now(),
            snapshot_hash=sha256(encoded.encode()).hexdigest(),
        )

    @classmethod
    def from_state(cls, value: object) -> SemanticSnapshot:
        if not isinstance(value, dict) or not value:
            return cls.empty()
        return cls.model_validate(value)


class EvidenceItem(StrictMemoryModel):
    evidence_id: str
    type: Literal[
        "user_instruction", "actual_result", "user_feedback", "business_validation"
    ]
    value: str
    eligible_for_consolidation: bool


class CheckpointRef(StrictMemoryModel):
    thread_id: str
    checkpoint_ns: str = ""
    checkpoint_id: str


class Episode(StrictMemoryModel):
    schema_version: Literal[1] = 1
    episode_id: UUID
    task_id: UUID
    branch_id: UUID
    user_id: UUID
    task_type: str
    intent: str
    constraints: list[str]
    interventions: list[dict[str, JsonValue]]
    evidence: list[EvidenceItem]
    outcome: Literal["completed", "failed", "needs_attention", "cancelled"]
    outcome_summary: str
    feedback: Literal["positive", "negative"] | None
    feedback_id: UUID | None = None
    salience: float = Field(ge=0, le=1)
    checkpoint_refs: dict[str, CheckpointRef | None]
    projection_revision: int = Field(ge=1)
    episode_status: Literal["pending", "ready", "failed", "stale"]
    episode_generated_at: datetime
    eligible_for_profile_update: bool = False
    task_archived: bool = False
    occurred_at: datetime


class RetrievedEpisode(StrictMemoryModel):
    episode_id: UUID
    scope: MemoryScope
    task_type: str
    summary: str
    episode_status: Literal["ready"]
    task_archived: bool = False
    relevance: float = Field(ge=0, le=1)
    recency: float = Field(ge=0, le=1)
    salience: float = Field(ge=0, le=1)
    final_score: float = Field(default=0, ge=0, le=1)

    @classmethod
    def from_state_list(cls, value: object) -> list[RetrievedEpisode]:
        if not isinstance(value, list):
            return []
        return [cls.model_validate(item) for item in value]


class EpisodeQuery(StrictMemoryModel):
    scope: MemoryScope
    task_type: str
    text: str
    limit: int = Field(ge=1, le=10)
    relevance_threshold: float = Field(ge=0, le=1)


class EvidenceRef(StrictMemoryModel):
    type: Literal["node_run", "quality_check", "user_intervention", "rollback"]
    id: str


class InstanceCritique(StrictMemoryModel):
    schema_version: Literal[1] = 1
    critique_id: UUID
    episode_id: UUID
    branch_id: UUID
    node_key: str
    critique_type: str
    observation: str
    root_cause_hypothesis: str
    recommendation: str
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    severity: Literal["low", "medium", "high"]
    generalization_candidate: bool
    critic_model: str
    critic_prompt_version: str
    status: Literal["active", "superseded", "rejected"]


class GuidanceValidation(StrictMemoryModel):
    evaluation_run_id: UUID
    passed_cases: int = Field(ge=1)
    failed_cases: int = Field(ge=0)
    approved_by: UUID | None = None


class AgentGuidance(StrictMemoryModel):
    guidance_key: str
    task_type: str
    version: int = Field(ge=1)
    rule: str
    applicability: dict[str, JsonValue] = Field(default_factory=dict)
    status: Literal["candidate", "validating", "active", "deprecated", "retired"]
    support_count: int = Field(ge=1)
    contradiction_count: int = Field(ge=0)
    source_critique_refs: list[str] = Field(min_length=1)
    validation: GuidanceValidation | None = None

    @classmethod
    def candidate(
        cls,
        *,
        guidance_key: str,
        task_type: str,
        rule: str,
        source_critique_refs: list[str],
    ) -> AgentGuidance:
        return cls(
            guidance_key=guidance_key,
            task_type=task_type,
            version=1,
            rule=rule,
            status="candidate",
            support_count=len(source_critique_refs),
            contradiction_count=0,
            source_critique_refs=source_critique_refs,
        )

    def activate(self, validation: GuidanceValidation | None) -> AgentGuidance:
        if validation is None or validation.failed_cases > 0:
            raise ValueError("guidance_validation_required")
        return self.model_copy(update={"status": "active", "validation": validation})


class RollbackRequestBody(StrictMemoryModel):
    checkpoint_id: str
    checkpoint_ns: str = ""
    mode: Literal["replay", "patch"]
    input_patch: dict[str, JsonValue] = Field(default_factory=dict)
    reason: str | None = Field(default=None, max_length=4000)


class RollbackResponse(StrictMemoryModel):
    id: UUID
    task_id: UUID
    new_branch_id: UUID
    status: str
