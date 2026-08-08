"""Validated task API request and response contracts."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from teaching_learning.approvals.models import ContentType
from teaching_learning.artifacts.models import ArtifactFormat
from teaching_learning.workflows.content_models import RoleContent

TaskTypeValue = Literal[
    "student_review",
    "teacher_prep",
    "lesson_plan",
    "teacher_exercise",
    "review_material",
    "teacher_homework",
    "self_exercise",
]
WaitingReason = Literal[
    "answer_required",
    "homework_attempt_required",
    "self_exercise_attempt_required",
    "approval_required",
    "review_approval_required",
    "teacher_confirmation_required",
    "wrong_book_selection_required",
]
_SOURCE_EXERCISE_IDS_BY_CLONE = "_source_exercise_ids_by_clone"


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    task_type: TaskTypeValue
    input: dict[str, JsonValue]

    @model_validator(mode="after")
    def validate_mode_input(self) -> "TaskCreateRequest":
        data = self.input
        if self.task_type in {"teacher_prep", "lesson_plan"}:
            if not isinstance(data.get("topic"), str):
                raise ValueError("lesson_topic_required")
            enabled = data.get("search_enabled", False)
            query = data.get("search_query", "")
            if enabled and (not isinstance(query, str) or not query.strip()):
                raise ValueError("search_query_required")
        elif self.task_type == "teacher_exercise":
            source_type = data.get("source_type")
            if source_type not in {"image", "text", "course_material"}:
                raise ValueError("invalid_question_source")
            if source_type == "image" and not data.get("image_uri"):
                raise ValueError("question_image_required")
            if source_type == "text" and not data.get("question_text"):
                raise ValueError("question_text_required")
            if source_type == "course_material" and not data.get("material_ids"):
                raise ValueError("exercise_material_required")
            if source_type in {"image", "text"} and not data.get("teacher_answer"):
                raise ValueError("teacher_answer_required")
        elif self.task_type in {"student_review", "review_material"}:
            if not data.get("material_ids") and not data.get("knowledge_point_ids"):
                if not data.get("source_sections"):
                    raise ValueError("review_context_required")
        elif self.task_type == "teacher_homework":
            if not data.get("homework_id"):
                raise ValueError("homework_id_required")
        elif self.task_type == "self_exercise":
            if not data.get("material_ids") and not data.get("knowledge_point_ids"):
                raise ValueError("exercise_context_required")
            if not data.get("question_types"):
                raise ValueError("question_types_required")
        return self


class ManualReviewResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feedback: str = Field(max_length=4000)

    @field_validator("feedback")
    @classmethod
    def trim_required_feedback(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("manual_review_feedback_required")
        return value


class ManualReviewResumeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    actor_id: UUID
    feedback: str
    status: Literal["pending", "published"]
    created_at: datetime


class WrongBookSelectionRequest(BaseModel):
    """学生对本次错题的全选、部分选择或不保存决策。"""

    model_config = ConfigDict(extra="forbid")

    selection: Literal["all", "partial", "none"]
    selected_wrong_question_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_selection_shape(self) -> "WrongBookSelectionRequest":
        if self.selection == "partial" and not self.selected_wrong_question_ids:
            raise ValueError("wrong_question_selection_required")
        if self.selection != "partial" and self.selected_wrong_question_ids:
            raise ValueError("unexpected_wrong_question_selection")
        return self


class WrongBookSelectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    actor_id: UUID
    version_id: UUID
    selected_wrong_question_ids: list[UUID]
    status: Literal["pending", "published"]
    created_at: datetime


class ExerciseResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    exercise_type: Literal["objective", "subjective"]
    prompt: str
    options: list[str] | None
    knowledge_point: str
    max_score: Decimal


class WeaknessResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    knowledge_point: str
    remediation: str


class ScoreResult(BaseModel):
    total_score: Decimal
    total_possible: Decimal
    error_rate: Decimal
    weaknesses: list[WeaknessResult]


class ContentVersionResult(BaseModel):
    id: UUID
    task_id: UUID
    version_number: int
    content_type: ContentType
    content: RoleContent
    parent_version_id: UUID | None
    created_at: datetime


class ArtifactResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    format: ArtifactFormat
    size_bytes: int


class TaskResult(BaseModel):
    exercises: list[ExerciseResult]
    version: ContentVersionResult | None
    score: ScoreResult | None
    artifacts: list[ArtifactResult]


class TaskAttentionDetail(BaseModel):
    stage: str
    llm_invoked: bool
    llm_attempts: int
    quality_issues: list[str]
    summary: str
    draft: RoleContent | None


class TaskActionContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wrong_question_ids: list[UUID] = Field(default_factory=list)


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID | None
    owner_id: UUID
    owner_role: Literal["student", "teacher"]
    task_type: str | None
    thread_id: str | None
    status: str
    input_snapshot: dict[str, object] | None
    error: str | None
    version_id: UUID | None
    created_at: datetime
    updated_at: datetime
    waiting_reason: WaitingReason | None = None
    action_context: TaskActionContext | None = None
    result: TaskResult | None = None
    attention: TaskAttentionDetail | None = None

    @field_validator("input_snapshot", mode="before")
    @classmethod
    def redact_source_exercise_mapping(
        cls, value: dict[str, object] | None
    ) -> dict[str, object] | None:
        if not isinstance(value, dict):
            return value
        return {
            key: item
            for key, item in value.items()
            if key != _SOURCE_EXERCISE_IDS_BY_CLONE
        }
