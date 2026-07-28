"""Teacher-published homework attempt and wrong-book workflow."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.student.scoring_graph import ScoredAttemptResult


class TeacherHomeworkState(BaseModel):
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
    version_id: UUID
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "waiting", "completed", "unavailable", "failed"] = (
        "pending"
    )


def route_availability(
    state: TeacherHomeworkState,
) -> Literal["wait", "unavailable"]:
    return "wait" if state.available and state.questions else "unavailable"


def wait_for_homework_attempt(state: TeacherHomeworkState) -> dict[str, object]:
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
    return "decision" if state.wrong_question_ids else "complete"


def await_wrong_book_selection(state: TeacherHomeworkState) -> dict[str, object]:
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


def build_teacher_homework_graph() -> Any:
    graph = StateGraph(TeacherHomeworkState)
    graph.add_node("load_published_homework", lambda _state: {})
    graph.add_node("wait_for_homework_attempt", wait_for_homework_attempt)
    graph.add_node("homework_unavailable", mark_unavailable)  # type: ignore[arg-type]
    graph.add_node("await_wrong_book_selection", await_wrong_book_selection)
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
