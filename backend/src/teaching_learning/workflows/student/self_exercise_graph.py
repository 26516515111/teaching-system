"""Input contract helpers for the future self-exercise capability."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.common.contracts.exercises import (
    CourseContextLoader,
    ExerciseSetStore,
    QuestionGenerator,
)
from teaching_learning.workflows.student.scoring_graph import ScoredAttemptResult
from teaching_learning.workflows.student.wrong_book_graph import (
    WrongQuestionSaver,
    build_wrong_book_graph,
)


class SelfExerciseConfig(BaseModel):
    """Options shared by every self-exercise question type."""

    model_config = ConfigDict(extra="forbid")

    material_ids: list[UUID] = Field(default_factory=list)
    knowledge_point_ids: list[UUID] = Field(default_factory=list)
    question_types: list[str] = Field(default_factory=list)
    difficulty: str = "medium"
    question_count: int = Field(default=10, ge=1, le=100)

    @model_validator(mode="after")
    def require_learning_context(self) -> "SelfExerciseConfig":
        if not self.material_ids and not self.knowledge_point_ids:
            raise ValueError("exercise_context_required")
        return self


def route_exercise_context(
    config: SelfExerciseConfig,
) -> Literal["build_context", "input_error"]:
    """Expose the one configuration branch used by the eventual capability."""

    return (
        "build_context"
        if config.material_ids or config.knowledge_point_ids
        else "input_error"
    )


class SelfExerciseState(SelfExerciseConfig):
    """自主习题状态：检索、生成、持久化、评分和错题选择跨 checkpoint 保存。"""
    thread_id: str
    task_id: UUID
    course_id: UUID
    actor_id: UUID
    version_id: UUID | None = None
    guidance: list[str] = Field(default_factory=list)
    context_chunks: list[dict[str, object]] = Field(default_factory=list)
    questions: list[dict[str, object]] = Field(default_factory=list)
    answers: dict[str, str] = Field(default_factory=dict)
    score: dict[str, object] | None = None
    wrong_question_ids: list[UUID] = Field(default_factory=list)
    selected_wrong_question_ids: list[UUID] = Field(default_factory=list)
    saved_wrong_question_ids: list[UUID] = Field(default_factory=list)
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "waiting", "completed", "failed"] = "pending"


def wait_for_attempt(state: SelfExerciseState) -> dict[str, object]:
    # 生成题目持久化成功后才允许暂停；version_id 是后续评分恢复的并发令牌。
    if state.version_id is None:
        return {"status": "failed"}
    # 恢复只接受同线程、任务、版本、学生且未消费的评分事件；输出错题 ID。
    raw = interrupt(
        {
            "kind": "self_exercise_attempt_required",
            "thread_id": state.thread_id,
            "task_id": str(state.task_id),
            "version_id": str(state.version_id),
        }
    )
    event = ResumeEvent.model_validate(raw)
    if not event.matches(
        thread_id=state.thread_id,
        task_id=state.task_id,
        version_id=state.version_id,
        actor_id=state.actor_id,
        event_type="attempt_scored",
        processed_event_ids=state.processed_event_ids,
    ):
        return {"status": "waiting"}
    try:
        result = ScoredAttemptResult.model_validate(event.payload)
    except ValueError:
        return {"status": "waiting"}
    return {
        "score": {
            "attempt_id": str(result.attempt_id),
            "error_rate": float(result.error_rate),
        },
        "wrong_question_ids": result.wrong_question_ids,
        "processed_event_ids": [*state.processed_event_ids, event.event_id],
        "status": "completed",
    }


def route_self_wrong(
    state: SelfExerciseState,
) -> Literal["decision", "complete"]:
    # 输入服务端评分错题，输出选择/完成路由；有错题时下一跳等待学生决策。
    return "decision" if state.wrong_question_ids else "complete"


def await_self_wrong_selection(state: SelfExerciseState) -> dict[str, object]:
    # 输入评分错题集合，输出经过身份/版本/子集校验的选择；下一跳写入错题本。
    if state.version_id is None:
        return {"status": "failed"}
    raw = interrupt(
        {
            "kind": "wrong_book_selection_required",
            "thread_id": state.thread_id,
            "task_id": str(state.task_id),
            "version_id": str(state.version_id),
            "wrong_question_ids": [str(item) for item in state.wrong_question_ids],
        }
    )
    event = ResumeEvent.model_validate(raw)
    if not event.matches(
        thread_id=state.thread_id,
        task_id=state.task_id,
        version_id=state.version_id,
        actor_id=state.actor_id,
        event_type="wrong_book_selection",
        processed_event_ids=state.processed_event_ids,
    ):
        return {"status": "waiting"}
    selection = event.payload.get("selected_wrong_question_ids", [])
    if not isinstance(selection, list):
        return {"status": "waiting"}
    selected = [UUID(str(item)) for item in selection]
    if not set(selected).issubset(set(state.wrong_question_ids)):
        return {"status": "waiting"}
    return {
        "selected_wrong_question_ids": selected,
        "saved_wrong_question_ids": selected,
        "processed_event_ids": [*state.processed_event_ids, event.event_id],
        "status": "completed",
    }


def complete_self_exercise(_state: SelfExerciseState) -> dict[str, object]:
    return {"status": "completed"}


def build_self_exercise_graph(
    *,
    context_loader: CourseContextLoader,
    question_generator: QuestionGenerator,
    exercise_store: ExerciseSetStore,
    wrong_question_saver: WrongQuestionSaver,
) -> Any:
    wrong_book_graph = build_wrong_book_graph(wrong_question_saver)

    async def build_context(state: SelfExerciseState) -> dict[str, object]:
        # 输入课程及用户选择，输出经过课程权限约束的检索片段；下一跳只负责生成题目。
        chunks = await context_loader(
            course_id=state.course_id,
            material_ids=state.material_ids,
            knowledge_point_ids=state.knowledge_point_ids,
        )
        return {"context_chunks": chunks}

    async def generate_questions(state: SelfExerciseState) -> dict[str, object]:
        # Provider 输出先由 ExerciseDraft 校验，再由 store 原子写入版本和题目；
        # 只有拿到持久化 version_id 后，下一跳才进入等待作答。
        drafts = await question_generator(
            context_chunks=state.context_chunks,
            question_types=state.question_types,
            difficulty=state.difficulty,
            question_count=state.question_count,
        )
        persisted = await exercise_store.persist_generated_set(
            task_id=state.task_id,
            course_id=state.course_id,
            questions=drafts,
        )
        return {
            "version_id": persisted.version_id,
            "questions": [
                question.model_dump(mode="json") for question in persisted.questions
            ],
            "status": "waiting",
        }

    async def select_and_save_wrong_questions(
        state: SelfExerciseState,
    ) -> dict[str, object]:
        # 输入恢复事件中的学生选择；输出真正写入错题本的 ID；下一跳结束自主习题图。
        selection = await_self_wrong_selection(state)
        selected = selection.get("selected_wrong_question_ids")
        if not isinstance(selected, list):
            return selection
        saved = await wrong_book_graph.ainvoke(
            {
                "actor_id": state.actor_id,
                "task_id": state.task_id,
                "wrong_question_ids": state.wrong_question_ids,
                "selection": (
                    "all"
                    if set(selected) == set(state.wrong_question_ids)
                    else "partial"
                    if selected
                    else "none"
                ),
                "selected_wrong_question_ids": selected,
            }
        )
        return {
            **selection,
            "saved_wrong_question_ids": saved["saved_wrong_question_ids"],
        }

    graph = StateGraph(SelfExerciseState)
    graph.add_node("build_context", build_context)
    graph.add_node("generate_questions", generate_questions)
    graph.add_node("wait_for_attempt", wait_for_attempt)
    graph.add_node("await_wrong_book_selection", select_and_save_wrong_questions)
    graph.add_node(
        "complete_self_exercise",
        complete_self_exercise,  # type: ignore[arg-type]
    )
    graph.add_edge(START, "build_context")
    graph.add_edge("build_context", "generate_questions")
    graph.add_edge("generate_questions", "wait_for_attempt")
    graph.add_conditional_edges(
        "wait_for_attempt",
        route_self_wrong,
        {
            "decision": "await_wrong_book_selection",
            "complete": "complete_self_exercise",
        },
    )
    graph.add_edge("await_wrong_book_selection", END)
    graph.add_edge("complete_self_exercise", END)
    return graph.compile()
