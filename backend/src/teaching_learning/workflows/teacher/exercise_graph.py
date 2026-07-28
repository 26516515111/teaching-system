"""教师图片、文本和课程资料出题工作流。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    course_id: UUID
    actor_id: UUID
    version_id: UUID | None = None
    source_type: Literal["image", "text", "course_material"]
    image_uri: str | None = None
    image_name: str | None = None
    image_mime_type: str | None = None
    question_text: str | None = None
    teacher_answer: str | None = None
    material_ids: list[UUID] = Field(default_factory=list)
    question_types: list[str] = Field(default_factory=list)
    difficulty: str = "medium"
    question_count: int = Field(default=1, ge=1, le=100)
    retrieved_chunks: list[dict[str, object]] = Field(default_factory=list)
    questions: list[dict[str, object]] = Field(default_factory=list)
    student_delivery_mode: Literal["image", "text", "structured"] | None = None
    status: Literal["pending", "completed", "needs_attention"] = "pending"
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
        if self.source_type == "course_material" and not self.material_ids:
            raise ValueError("exercise_material_required")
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
            "status": "completed",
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

    async def load_material_context(state: TeacherExerciseState) -> dict[str, object]:
        # 输入教师选择的课程资料；输出课程内可追溯片段；下一跳调用题目 Provider。
        chunks = await context_loader(
            course_id=state.course_id,
            material_ids=state.material_ids,
            knowledge_point_ids=[],
        )
        return {"retrieved_chunks": chunks}

    async def generate_material_questions(
        state: TeacherExerciseState,
    ) -> dict[str, object]:
        # 输入检索片段和出题参数；输出经校验并持久化的题目；下一跳结束教师任务。
        drafts = await question_generator(
            context_chunks=state.retrieved_chunks,
            question_types=state.question_types,
            difficulty=state.difficulty,
            question_count=state.question_count,
        )
        return await persist_drafts(state, drafts, "structured")

    graph = StateGraph(TeacherExerciseState)
    graph.add_node("route_source", lambda _state: {})
    graph.add_node("store_image_question", store_image_question)
    graph.add_node("store_text_question", store_text_question)
    graph.add_node("load_material_context", load_material_context)
    graph.add_node("generate_material_questions", generate_material_questions)
    graph.add_edge(START, "route_source")
    graph.add_conditional_edges(
        "route_source",
        route_question_source,
        {
            "image": "store_image_question",
            "text": "store_text_question",
            "course_material": "load_material_context",
        },
    )
    graph.add_edge("load_material_context", "generate_material_questions")
    graph.add_edge("store_image_question", END)
    graph.add_edge("store_text_question", END)
    graph.add_edge("generate_material_questions", END)
    return graph.compile()
