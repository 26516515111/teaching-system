"""Stable JSON-safe context accepted by role parent graphs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

WorkflowRole = Literal["student", "teacher"]
WorkflowTaskType = Literal[
    "student_review",
    "teacher_prep",
    "lesson_plan",
    "teacher_exercise",
    "review_material",
    "teacher_homework",
    "self_exercise",
]


class WorkflowContext(BaseModel):
    """Minimal checkpoint-safe metadata shared by workflow capabilities."""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    task_id: str
    course_id: str
    actor_id: str
    actor_role: WorkflowRole
    mode: str
    status: str = "pending"
    error_code: str | None = None
    attention_required: bool = False
    version_id: str | None = None
    event_id: str | None = None


class WorkflowInvocation(BaseModel):
    """Validated immutable API snapshots accepted at a parent graph boundary."""

    model_config = ConfigDict(extra="forbid")

    role: WorkflowRole
    task_type: WorkflowTaskType
    authenticated_profile: dict[str, JsonValue]
    task_input: dict[str, JsonValue]

    def validate_profile_role(self) -> None:
        """Reject snapshots whose claimed and authenticated roles disagree."""

        if self.authenticated_profile.get("role") != self.role:
            raise ValueError("invalid_role_task")
        allowed_tasks = {
            "student": {
                "student_review",
                "review_material",
                "teacher_homework",
                "self_exercise",
            },
            "teacher": {"teacher_prep", "lesson_plan", "teacher_exercise"},
        }[self.role]
        if self.task_type not in allowed_tasks:
            raise ValueError("invalid_role_task")
        input_task_type = self.task_input.get("task_type")
        if input_task_type is not None and input_task_type != self.task_type:
            raise ValueError("invalid_role_task")
