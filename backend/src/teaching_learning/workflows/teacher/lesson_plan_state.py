"""Public parent interface and private state for the Plan Agent subgraph."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LessonPlanAgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: UUID
    task_id: UUID
    plan_prompt: str
    generation_options: dict[str, str]
    trusted_knowledge_scope: dict[str, Any]


class LessonPlanAgentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["completed", "needs_attention", "waiting_approval"]
    version_id: UUID | None = None
    draft_content: dict[str, Any] = Field(default_factory=dict)


class LessonPlanInternalState(LessonPlanAgentInput):
    messages: list[Any] = Field(default_factory=list)
    rag_evidence: list[dict[str, Any]] = Field(default_factory=list)
    format_feedback: list[str] = Field(default_factory=list)
    human_feedback: str | None = None
    format_attempts: int = 0
    model_call_count: int = 0
