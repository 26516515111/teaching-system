"""Teacher-published homework attempt and wrong-book workflow."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.common.contracts.exercises import ExerciseSetStore
from teaching_learning.workflows.student.scoring_graph import ScoredAttemptResult
from teaching_learning.workflows.student.wrong_book_graph import (
    WrongQuestionSaver,
    build_wrong_book_graph,
)


class TeacherHomeworkState(BaseModel):
    """教师作业状态：准备学生副本，等待评分，再按学生选择保存错题。"""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    task_id: UUID
    course_id: UUID
    actor_id: UUID
    homework_id: UUID
    questions: list[dict[str, object]] = Field(default_factory=list)
    available: bool = True
    answers: dict[str, str] = Field(default_factory=dict)
    score: dict[str, object] | None = None
    wrong_question_ids: list[UUID] = Field(default_factory=list)
    selected_wrong_question_ids: list[UUID] = Field(default_factory=list)
    saved_wrong_question_ids: list[UUID] = Field(default_factory=list)
    version_id: UUID | None = None
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "waiting", "completed", "unavailable", "failed"] = (
        "pending"
    )


def route_availability(
    state: TeacherHomeworkState,
) -> Literal["wait", "unavailable"]:
    # 输入作业加载结果，输出等待/不可用路由；下一跳等待作答或终止。
    return "wait" if state.available and state.questions else "unavailable"


def wait_for_homework_attempt(state: TeacherHomeworkState) -> dict[str, object]:
    # 上一节点必须先准备学生自己的题目版本；没有版本时不能生成可恢复 interrupt。
    if state.version_id is None:
        return {"status": "failed"}
    # 恢复只接受同线程、任务、版本、学生且未消费的评分事件；输出错题 ID。
    raw = interrupt(
        {
            "kind": "homework_attempt_required",
            "thread_id": state.thread_id,
            "task_id": str(state.task_id),
            "version_id": str(state.version_id),
        }
    )
    try:
        event = ResumeEvent.model_validate(raw)
    except ValidationError:
        return {"status": "waiting"}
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
    except ValidationError:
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


def mark_unavailable(_state: TeacherHomeworkState) -> dict[str, object]:
    return {"status": "unavailable"}


def route_wrong_questions(
    state: TeacherHomeworkState,
) -> Literal["decision", "complete"]:
    # 输入服务端评分错题，输出选择/完成路由；有错题时下一跳等待学生决策。
    return "decision" if state.wrong_question_ids else "complete"


def await_wrong_book_selection(state: TeacherHomeworkState) -> dict[str, object]:
    # 输入评分错题集合，输出经过子集校验的选择；下一跳由 saver 持久化并完成。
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


def complete_homework(_state: TeacherHomeworkState) -> dict[str, object]:
    return {"status": "completed"}


def build_teacher_homework_graph(
    exercise_store: ExerciseSetStore, wrong_question_saver: WrongQuestionSaver
) -> Any:
    wrong_book_graph = build_wrong_book_graph(wrong_question_saver)

    async def load_published_homework(
        state: TeacherHomeworkState,
    ) -> dict[str, object]:
        # 输入是学生任务、教师作业和课程 ID；adapter 原子克隆题目并返回新版本，
        # 输出交给 wait 节点，未找到已发布作业则转入 unavailable。
        prepared = await exercise_store.prepare_homework_attempt(
            task_id=state.task_id,
            homework_id=state.homework_id,
            course_id=state.course_id,
        )
        if prepared is None:
            return {"available": False, "questions": [], "status": "unavailable"}
        return {
            "available": True,
            "version_id": prepared.version_id,
            "questions": [
                question.model_dump(mode="json") for question in prepared.questions
            ],
            "status": "waiting",
        }

    async def select_and_save_wrong_questions(
        state: TeacherHomeworkState,
    ) -> dict[str, object]:
        # 输入恢复事件中的学生选择；输出真正写入错题本的 ID；下一跳结束作业图。
        selection = await_wrong_book_selection(state)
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

    graph = StateGraph(TeacherHomeworkState)
    graph.add_node("load_published_homework", load_published_homework)
    graph.add_node("wait_for_homework_attempt", wait_for_homework_attempt)
    graph.add_node("homework_unavailable", mark_unavailable)  # type: ignore[arg-type]
    graph.add_node("await_wrong_book_selection", select_and_save_wrong_questions)
    graph.add_node("complete_homework", complete_homework)  # type: ignore[arg-type]
    graph.add_edge(START, "load_published_homework")
    graph.add_conditional_edges(
        "load_published_homework",
        route_availability,
        {
            "wait": "wait_for_homework_attempt",
            "unavailable": "homework_unavailable",
        },
    )
    graph.add_conditional_edges(
        "wait_for_homework_attempt",
        route_wrong_questions,
        {"decision": "await_wrong_book_selection", "complete": "complete_homework"},
    )
    graph.add_edge("await_wrong_book_selection", END)
    graph.add_edge("complete_homework", END)
    graph.add_edge("homework_unavailable", END)
    return graph.compile()
