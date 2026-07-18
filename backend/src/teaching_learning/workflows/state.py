"""JSON-safe state contracts for the composed teaching workflow."""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator

UserRoleValue = Literal["student", "teacher"]
TaskType = Literal["student_review", "teacher_prep"]


class ParentInvocation(BaseModel):
    """Strict immutable snapshots accepted at the parent graph boundary."""

    model_config = ConfigDict(extra="forbid")

    role: UserRoleValue
    task_type: TaskType
    authenticated_profile: dict[str, JsonValue]
    task_input: dict[str, JsonValue]

    @model_validator(mode="after")
    def require_matching_role_and_task(self) -> "ParentInvocation":
        expected_task = {
            "student": "student_review",
            "teacher": "teacher_prep",
        }[self.role]
        if self.task_type != expected_task:
            raise ValueError("invalid_role_task")
        if self.authenticated_profile.get("role") != self.role:
            raise ValueError("invalid_role_task")
        input_task_type = self.task_input.get("task_type")
        if input_task_type is not None and input_task_type != self.task_type:
            raise ValueError("invalid_role_task")
        return self


class ParentState(TypedDict, total=False):
    """Union of parent metadata and JSON-compatible child graph channels."""

    role: UserRoleValue
    task_type: TaskType
    authenticated_profile: dict[str, JsonValue]
    task_input: dict[str, JsonValue]
    visited_nodes: Annotated[list[str], operator.add]
    final_output: dict[str, JsonValue]

    task_id: str
    learning_goal: str
    topic: str
    source_sections: list[dict[str, str]]
    course_chunks: list[JsonValue]
    current_information_required: bool
    outline: JsonValue
    gaps: list[JsonValue]
    understanding_attempts: int
    needs_web_research: bool
    needs_attention: bool
    error_summary: str | None
    search_questions: list[JsonValue]
    web_sources: list[JsonValue]
    search_attempts: int
    research_status: str

    status: str
    version_id: str
    approved_version_id: str | None
    remediation_round: int
    revision_count: int
    high_error_threshold: float
    error_rate: float
    scoring_evidence: dict[str, JsonValue]
    rejection_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool
    draft_content: dict[str, JsonValue]
    approved_content: dict[str, JsonValue]
    quality_attempts: int


def validate_parent_invocation(state: ParentState) -> ParentInvocation:
    """Validate routing metadata without retaining caller-owned mutable values."""

    try:
        return ParentInvocation.model_validate(
            {
                "role": state.get("role"),
                "task_type": state.get("task_type"),
                "authenticated_profile": state.get("authenticated_profile"),
                "task_input": state.get("task_input"),
            }
        )
    except (TypeError, ValueError) as error:
        raise ValueError("invalid_role_task") from error
