"""Input contract helpers for the future self-exercise capability."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.student.scoring_graph import ScoredAttemptResult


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
    thread_id: str
    task_id: UUID
    course_id: UUID
    actor_id: UUID
    version_id: UUID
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


def build_context(state: SelfExerciseState) -> dict[str, object]:
    return {
        "context_chunks": [
            {
                "material_ids": [str(item) for item in state.material_ids],
                "knowledge_point_ids": [
                    str(item) for item in state.knowledge_point_ids
                ],
            }
        ]
    }


def generate_questions(state: SelfExerciseState) -> dict[str, object]:
    question_types = state.question_types or ["objective"]
    questions = [
        {
            "id": str(UUID(int=index + 1)),
            "question_type": question_types[index % len(question_types)],
            "prompt": f"Question {index + 1} ({state.difficulty})",
            "standard_answer": "course evidence",
            "max_score": 1,
        }
        for index in range(state.question_count)
    ]
    return {"questions": questions, "status": "waiting"}


def wait_for_attempt(state: SelfExerciseState) -> dict[str, object]:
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
    return "decision" if state.wrong_question_ids else "complete"


def await_self_wrong_selection(state: SelfExerciseState) -> dict[str, object]:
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


def build_self_exercise_graph() -> Any:
    graph = StateGraph(SelfExerciseState)
    graph.add_node("build_context", build_context)
    graph.add_node("generate_questions", generate_questions)
    graph.add_node("wait_for_attempt", wait_for_attempt)
    graph.add_node("await_wrong_book_selection", await_self_wrong_selection)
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
