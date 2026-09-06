"""教师图片、文本和课程资料出题工作流。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from teaching_learning.memory.prompt_context import MemoryPromptContext
from teaching_learning.memory.schemas import RetrievedEpisode, SemanticSnapshot
from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.common.contracts.exercises import (
    CourseContextLoader,
    ExerciseDraft,
    ExerciseSetStore,
    QuestionGenerator,
)


class TeacherExerciseState(BaseModel):
    """教师出题状态：输入来源信息，输出持久化版本和可评分题目。"""

    model_config = ConfigDict(extra="forbid")
    task_id: UUID
    thread_id: str = ""
    course_id: UUID
    actor_id: UUID
    version_id: UUID | None = None
    approved_version_id: UUID | None = None
    source_type: Literal["image", "text", "course_material"]
    image_uri: str | None = None
    image_name: str | None = None
    image_mime_type: str | None = None
    question_text: str | None = None
    teacher_answer: str | None = None
    material_ids: list[UUID] = Field(default_factory=list)
    knowledge_scope: dict[str, object] = Field(default_factory=dict)
    selected_document_ids: list[UUID] = Field(default_factory=list)
    question_types: list[str] = Field(default_factory=list)
    difficulty: str = "medium"
    question_count: int = Field(default=1, ge=1, le=100)
    task_input: dict[str, object] = Field(default_factory=dict)
    user_memory_context: dict[str, object] = Field(default_factory=dict)
    retrieved_episode_context: list[dict[str, object]] = Field(default_factory=list)
    retrieved_chunks: list[dict[str, object]] = Field(default_factory=list)
    rag_evidence: list[dict[str, object]] = Field(default_factory=list)
    messages: list[Any] = Field(default_factory=list)
    rag_call_count: int = 0
    question_format_attempts: int = 0
    question_format_report: dict[str, object] = Field(default_factory=dict)
    disabled_tools: list[str] = Field(default_factory=list)
    tool_circuit_events: list[dict[str, object]] = Field(default_factory=list)
    questions: list[dict[str, object]] = Field(default_factory=list)
    student_delivery_mode: Literal["image", "text", "structured"] | None = None
    status: Literal["pending", "waiting_approval", "completed", "needs_attention"] = (
        "pending"
    )
    waiting_reason: Literal["teacher_confirmation_required"] | None = None
    error_code: str | None = None

    @model_validator(mode="after")
    def validate_source(self) -> "TeacherExerciseState":
        if self.source_type == "image" and (
            not self.image_uri or not self.teacher_answer
        ):
            raise ValueError("image_question_and_answer_required")
        if self.source_type == "text" and (
            not self.question_text or not self.teacher_answer
        ):
            raise ValueError("text_question_and_answer_required")
        if (
            self.source_type == "course_material"
            and not self.material_ids
            and not self.knowledge_scope
            and self.task_input.get("knowledge_scope") is None
        ):
            raise ValueError("exercise_material_or_scope_required")
        return self


def route_question_source(
    state: TeacherExerciseState,
) -> Literal["image", "text", "course_material"]:
    """输入已校验状态，输出唯一来源路由；下一跳存储手工题或加载课程资料。"""

    return state.source_type


def build_teacher_exercise_graph(
    *,
    context_loader: CourseContextLoader,
    question_generator: QuestionGenerator,
    exercise_store: ExerciseSetStore,
) -> Any:
    """装配教师出题图，所有分支都以持久化题目集作为完成条件。"""

    async def persist_drafts(
        state: TeacherExerciseState, drafts: list[ExerciseDraft], mode: str
    ) -> dict[str, object]:
        # 输入严格题目草稿；输出版本和题目快照；下一跳结束教师任务。
        persisted = await exercise_store.persist_generated_set(
            task_id=state.task_id,
            course_id=state.course_id,
            questions=drafts,
        )
        return {
            "version_id": persisted.version_id,
            "questions": [item.model_dump(mode="json") for item in persisted.questions],
            "student_delivery_mode": mode,
            "status": "waiting_approval",
            "waiting_reason": "teacher_confirmation_required",
        }

    async def store_image_question(state: TeacherExerciseState) -> dict[str, object]:
        # 输入教师图片 URI 与答案；输出可按 rubric 判分的主观题；下一跳持久化完成。
        return await persist_drafts(
            state,
            [
                ExerciseDraft(
                    exercise_type="subjective",
                    prompt=f"请查看题目图片并作答：{state.image_uri}",
                    standard_answer=state.teacher_answer,
                    rubric={"standard_answer": state.teacher_answer or ""},
                    knowledge_point=(state.image_name or "图片题")[:200],
                    max_score=Decimal("10"),
                )
            ],
            "image",
        )

    async def store_text_question(state: TeacherExerciseState) -> dict[str, object]:
        # 输入教师文本题与答案；输出可按 rubric 判分的主观题；下一跳持久化完成。
        return await persist_drafts(
            state,
            [
                ExerciseDraft(
                    exercise_type="subjective",
                    prompt=state.question_text or "",
                    standard_answer=state.teacher_answer,
                    rubric={"standard_answer": state.teacher_answer or ""},
                    knowledge_point="教师自定义题目",
                    max_score=Decimal("10"),
                )
            ],
            "text",
        )

    async def question_agent(state: TeacherExerciseState) -> dict[str, object]:
        # Course material enters the agent directly; retrieval remains server-scoped.
        chunks = await context_loader(
            course_id=state.course_id,
            material_ids=state.material_ids,
            knowledge_point_ids=[],
        )
        memory_context = MemoryPromptContext(max_chars=16_384).render(
            task_input=state.task_input,
            snapshot=SemanticSnapshot.from_state(state.user_memory_context),
            episodes=RetrievedEpisode.from_state_list(state.retrieved_episode_context),
        )
        drafts = await question_generator(
            context_chunks=chunks,
            question_types=state.question_types,
            difficulty=state.difficulty,
            question_count=state.question_count,
            memory_context=memory_context,
        )
        return await persist_drafts(state, drafts, "structured")

    def await_teacher_confirmation(state: TeacherExerciseState) -> dict[str, object]:
        """Pause after generation and consume the durable approval resume event."""
        if state.version_id is None:
            raise ValueError("exercise_version_required_for_approval")
        raw = interrupt(
            {
                "kind": "teacher_confirmation_required",
                "thread_id": state.thread_id,
                "task_id": str(state.task_id),
                "version_id": str(state.version_id),
            }
        )
        try:
            event = ResumeEvent.model_validate(raw)
        except ValidationError:
            return {"status": "waiting_approval"}
        if not event.matches(
            thread_id=state.thread_id,
            task_id=state.task_id,
            version_id=state.version_id,
            actor_id=state.actor_id,
            event_type="approval_decision",
            processed_event_ids=[],
        ):
            return {"status": "waiting_approval"}
        decision = event.payload.get("decision")
        if decision == "approved":
            return {
                "status": "completed",
                "waiting_reason": None,
                "approved_version_id": state.version_id,
            }
        return {"status": "needs_attention", "waiting_reason": None}

    graph = StateGraph(TeacherExerciseState)
    graph.add_node("route_source", lambda _state: {})
    graph.add_node("store_image_question", store_image_question)
    graph.add_node("store_text_question", store_text_question)
    graph.add_node("question_agent", question_agent)
    graph.add_edge(START, "route_source")
    graph.add_conditional_edges(
        "route_source",
        route_question_source,
        {
            "image": "store_image_question",
            "text": "store_text_question",
            "course_material": "question_agent",
        },
    )
    graph.add_node("await_teacher_confirmation", await_teacher_confirmation)
    graph.add_edge("store_image_question", "await_teacher_confirmation")
    graph.add_edge("store_text_question", "await_teacher_confirmation")
    graph.add_edge("question_agent", "await_teacher_confirmation")
    graph.add_edge("await_teacher_confirmation", END)
    return graph.compile()
