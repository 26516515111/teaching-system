"""Offline-only Agent Guidance candidate construction."""

from dataclasses import dataclass
from uuid import UUID

from teaching_learning.memory.schemas import AgentGuidance


@dataclass(frozen=True)
class CritiqueRef:
    critique_id: str
    episode_id: UUID
    task_id: UUID


def build_guidance_candidate(
    *, guidance_key: str, task_type: str, rule: str, critique_refs: list[CritiqueRef]
) -> AgentGuidance:
    if len({ref.task_id for ref in critique_refs}) < 3:
        raise ValueError("guidance_requires_three_independent_critiques")
    return AgentGuidance.candidate(
        guidance_key=guidance_key,
        task_type=task_type,
        rule=rule,
        source_critique_refs=[ref.critique_id for ref in critique_refs],
    )
