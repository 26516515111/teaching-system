"""Student-only parent graph with independent business mode routing."""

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
from teaching_learning.workflows.student.student_state import (
    StudentMode,
    StudentParentState,
)


def route_student_mode(state: StudentParentState) -> StudentMode:
    """Route a validated student invocation to exactly one business capability."""

    return state["mode"]


def _validate_student_context(state: StudentParentState) -> StudentParentState:
    context = WorkflowInvocation.model_validate(
        {
            "role": state.get("role"),
            "task_type": state.get("task_type"),
            "authenticated_profile": state.get("authenticated_profile"),
            "task_input": state.get("task_input"),
        }
    )
    context.validate_profile_role()
    if context.role != "student":
        raise ValueError("invalid_role_task")
    mode_by_task = {
        "student_review": "review_material",
        "review_material": "review_material",
        "teacher_homework": "teacher_homework",
        "self_exercise": "self_exercise",
    }
    mode = mode_by_task.get(context.task_type)
    if mode not in {"review_material", "teacher_homework", "self_exercise"}:
        raise ValueError("invalid_role_task")
    return {
        "role": "student",
        "task_type": context.task_type,
        "mode": cast(StudentMode, mode),
        "authenticated_profile": context.authenticated_profile,
        "task_input": context.task_input,
    }


def _finalize(state: StudentParentState) -> StudentParentState:
    output: dict[str, JsonValue] = {}
    for key in (
        "task_id",
        "task_type",
        "status",
        "version_id",
        "approved_version_id",
        "attention_summary",
    ):
        value = state.get(key)
        if value is not None:
            output[key] = cast(JsonValue, value)
    return {"visited_nodes": ["final_output"], "final_output": output}


def build_student_parent_graph(
    *,
    review_material_graph: Any,
    teacher_homework_graph: Any,
    self_exercise_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """Compile the student domain without importing teacher workflow code."""

    graph = StateGraph(StudentParentState)
    graph.add_node("validate_student_context", _validate_student_context)
    graph.add_node("review_material", review_material_graph)
    graph.add_node("teacher_homework", teacher_homework_graph)
    graph.add_node("self_exercise", self_exercise_graph)
    graph.add_node("final_output", _finalize)
    graph.add_edge(START, "validate_student_context")
    graph.add_conditional_edges(
        "validate_student_context",
        route_student_mode,
        {
            "review_material": "review_material",
            "teacher_homework": "teacher_homework",
            "self_exercise": "self_exercise",
        },
    )
    graph.add_edge("review_material", "final_output")
    graph.add_edge("teacher_homework", "final_output")
    graph.add_edge("self_exercise", "final_output")
    graph.add_edge("final_output", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
