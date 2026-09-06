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
    TypeAdapter,
    field_validator,
    model_validator,
)

from teaching_learning.approvals.models import ContentType
from teaching_learning.assessments.schemas import AnswerReview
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
_UUID_LIST = TypeAdapter(list[UUID])
_SOURCE_EXERCISE_IDS_BY_CLONE = "_source_exercise_ids_by_clone"


class KnowledgeScope(BaseModel):
    """The only document range accepted from task creation clients."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["all_documents", "selected_documents"] = "all_documents"
    selected_document_ids: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_selection(self) -> "KnowledgeScope":
        if len(self.selected_document_ids) != len(set(self.selected_document_ids)):
            raise ValueError("duplicate_selected_document_id")
        if self.mode == "all_documents" and self.selected_document_ids:
            raise ValueError("unexpected_selected_document_ids")
        if self.mode == "selected_documents" and not self.selected_document_ids:
            raise ValueError("selected_documents_required")
        return self


class PlanGenerationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    length: Literal["concise", "standard", "detailed"] = "standard"
    style: Literal["lecture", "interactive", "inquiry", "project_based"] = "lecture"


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    task_type: TaskTypeValue
    input: dict[str, JsonValue]

    @model_validator(mode="after")
    def validate_mode_input(self) -> "TaskCreateRequest":
        data = self.input
        if "material_ids" in data:
            material_ids = _UUID_LIST.validate_python(data["material_ids"])
            if len(material_ids) != len(set(material_ids)):
                raise ValueError("duplicate_material_id")
        if self.task_type in {"teacher_prep", "lesson_plan"}:
            topic = data.get("topic")
            if not isinstance(topic, str) or not topic.strip():
                raise ValueError("lesson_topic_required")
            plan_prompt = data.get("plan_prompt", topic)
            if not isinstance(plan_prompt, str) or not plan_prompt.strip():
                raise ValueError("plan_prompt_required")
            if len(plan_prompt.strip()) > 20_000:
                raise ValueError("plan_prompt_too_long")
            self._validate_knowledge_scope(data)
            self._validate_generation_options(data)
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
            if source_type == "course_material":
                self._validate_knowledge_scope(data, legacy_material_ids=True)
                question_types = data.get("question_types")
                if not isinstance(question_types, list) or not question_types:
                    raise ValueError("question_types_required")
                if any(
                    item not in {"objective", "subjective"} for item in question_types
                ):
                    raise ValueError("invalid_question_type")
                if data.get("difficulty", "medium") not in {"easy", "medium", "hard"}:
                    raise ValueError("invalid_question_difficulty")
                count = data.get("question_count", 1)
                if (
                    not isinstance(count, int)
                    or isinstance(count, bool)
                    or not 1 <= count <= 100
                ):
                    raise ValueError("invalid_question_count")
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

    @staticmethod
    def _validate_knowledge_scope(
        data: dict[str, JsonValue], *, legacy_material_ids: bool = False
    ) -> None:
        raw_scope = data.get("knowledge_scope")
        if raw_scope is None:
            # Old clients selected files through material_ids. Preserve that payload
            # while normalizing it in the service before the workflow is invoked.
            if legacy_material_ids and data.get("material_ids"):
                _UUID_LIST.validate_python(data["material_ids"])
            return
        scope = KnowledgeScope.model_validate(raw_scope)
        if legacy_material_ids and scope.mode == "selected_documents":
            return

    @staticmethod
    def _validate_generation_options(data: dict[str, JsonValue]) -> None:
        raw_options = data.get("generation_options")
        if raw_options is not None:
            PlanGenerationOptions.model_validate(raw_options)


class TaskFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: Literal["positive", "negative"]


class TaskFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    task_id: UUID
    branch_id: UUID
    rating: Literal["positive", "negative"]
    profile_update_status: str
    created_at: datetime


class LessonPlanSuggestionRequest(BaseModel):
    """生成教案表单提示所需的最小可信输入。"""

    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    material_ids: list[UUID] = Field(default_factory=list, max_length=20)
    topic: str = Field(default="", max_length=500)
    reference_content: str = Field(default="", max_length=20_000)

    @model_validator(mode="after")
    def normalize_input(self) -> "LessonPlanSuggestionRequest":
        self.topic = self.topic.strip()
        self.reference_content = self.reference_content.strip()
        if len(self.material_ids) != len(set(self.material_ids)):
            raise ValueError("duplicate_material_id")
        return self


class LessonPlanSuggestionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=500)
    reference_content: str = Field(min_length=1, max_length=20_000)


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


class ExercisePublicationResponse(BaseModel):
    task_id: UUID
    version_id: UUID
    assigned_count: int = Field(ge=0)
    student_task_ids: list[UUID]
    published_at: datetime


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
    answer_reviews: list[AnswerReview] = Field(default_factory=list)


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


class TaskDeletionResponse(BaseModel):
    """An owner-visible audit record for a soft-deleted preparation task."""

    model_config = ConfigDict(from_attributes=True)

    task_id: UUID
    course_id: UUID | None
    task_type: str | None
    topic: str | None
    prior_status: str
    deleted_at: datetime
    deleted_by_id: UUID
