"""Teacher-only parent graph with independent lesson and exercise routes."""

from __future__ import annotations

import warnings
from typing import Any, cast

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from pydantic import JsonValue

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.workflows.common.contracts.context import WorkflowInvocation
from teaching_learning.workflows.teacher.teacher_state import (
    TeacherMode,
    TeacherParentState,
)


def route_teacher_mode(state: TeacherParentState) -> TeacherMode:
    """Route a validated teacher invocation to exactly one business capability."""

    return state["mode"]


def _validate_teacher_context(state: TeacherParentState) -> TeacherParentState:
    context = WorkflowInvocation.model_validate(
        {
            "role": state.get("role"),
            "task_type": state.get("task_type"),
            "authenticated_profile": state.get("authenticated_profile"),
            "task_input": state.get("task_input"),
        }
    )
    context.validate_profile_role()
    if context.role != "teacher":
        raise ValueError("invalid_role_task")
    mode_by_task = {
        "teacher_prep": "lesson_plan",
        "lesson_plan": "lesson_plan",
        "teacher_exercise": "teacher_exercise",
    }
    mode = mode_by_task.get(context.task_type)
    if mode not in {"lesson_plan", "teacher_exercise"}:
        raise ValueError("invalid_role_task")
    return {
        "role": "teacher",
        "task_type": context.task_type,
        "mode": cast(TeacherMode, mode),
        "authenticated_profile": context.authenticated_profile,
        "task_input": context.task_input,
    }


def _finalize(state: TeacherParentState) -> TeacherParentState:
    output: dict[str, JsonValue] = {}
    for key in (
        "task_id",
        "task_type",
        "status",
        "version_id",
        "approved_version_id",
        "attention_summary",
        "draft_content",
    ):
        value = state.get(key)
        if value is not None:
            output[key] = cast(JsonValue, value)
    return {"visited_nodes": ["final_output"], "final_output": output}


def build_teacher_parent_graph(
    *,
    lesson_plan_graph: Any,
    teacher_exercise_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """Compile the teacher domain without importing student workflow code."""

    graph = StateGraph(TeacherParentState)
    graph.add_node("validate_teacher_context", _validate_teacher_context)
    graph.add_node("lesson_plan", lesson_plan_graph)
    graph.add_node("teacher_exercise", teacher_exercise_graph)
    graph.add_node("final_output", _finalize)
    graph.add_edge(START, "validate_teacher_context")
    graph.add_conditional_edges(
        "validate_teacher_context",
        route_teacher_mode,
        {"lesson_plan": "lesson_plan", "teacher_exercise": "teacher_exercise"},
    )
    graph.add_edge("lesson_plan", "final_output")
    graph.add_edge("teacher_exercise", "final_output")
    graph.add_edge("final_output", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
