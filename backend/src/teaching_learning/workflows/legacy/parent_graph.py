"""Parent LangGraph that composes existing understanding and role subgraphs."""

from __future__ import annotations

import warnings
from typing import Any, Literal, cast

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from pydantic import JsonValue

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.workflows.legacy.parent_state import (
    ParentState,
    validate_parent_invocation,
)


def route_task_type(
    state: ParentState,
) -> Literal["student_review", "teacher_prep"]:
    """Route only the two role-compatible task types validated at entry."""

    task_type = state["task_type"]
    if task_type not in {"student_review", "teacher_prep"}:
        raise ValueError("invalid_legacy_task")
    return cast(Literal["student_review", "teacher_prep"], task_type)


def route_research(state: ParentState) -> Literal["web_research", "task_type"]:
    """Run S5 only when S3 explicitly records that research is needed."""

    return "web_research" if state.get("needs_web_research", False) else "task_type"


def _validate(state: ParentState) -> ParentState:
    invocation = validate_parent_invocation(state)
    return {
        "role": invocation.role,
        "task_type": invocation.task_type,
        "authenticated_profile": invocation.authenticated_profile,
        "task_input": invocation.task_input,
    }


def _visit(name: str):  # type: ignore[no-untyped-def]
    # 这些标记节点用于在父图执行轨迹中显示实际选择的子图路径。
    # 它们只记录访问情况，不把具体业务逻辑塞进编排层。
    def visit(_state: ParentState) -> ParentState:
        return {"visited_nodes": [name]}

    return visit


def _finalize(state: ParentState) -> ParentState:
    output: dict[str, JsonValue] = {}
    for key in (
        "task_id",
        "task_type",
        "status",
        "version_id",
        "approved_version_id",
        "needs_attention",
        "error_summary",
        "quality_attempts",
        "quality_issues",
        "attention_summary",
        "draft_content",
    ):
        if (value := state.get(key)) is not None:
            output[key] = cast(JsonValue, value)
    return {"visited_nodes": ["final_output"], "final_output": output}


def build_parent_graph(
    *,
    understanding_graph: Any,
    research_graph: Any,
    student_graph: Any,
    teacher_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """Compose injected child graphs while keeping their business logic isolated."""

    # 父图只负责路由和状态组合；各领域图以已编译子图的形式注入，
    # 因此每个子图都可以独立测试、独立配置。
    graph = StateGraph(ParentState)
    graph.add_node("validate", _validate)
    graph.add_node("understanding", _visit("understanding"))
    graph.add_node("understanding_graph", understanding_graph)
    graph.add_node("web_research", _visit("web_research"))
    graph.add_node("web_research_graph", research_graph)
    graph.add_node("student_review", _visit("student_review"))
    graph.add_node("student_review_graph", student_graph)
    graph.add_node("teacher_prep", _visit("teacher_prep"))
    graph.add_node("teacher_prep_graph", teacher_graph)
    graph.add_node("final_output", _finalize)

    graph.add_edge(START, "validate")
    graph.add_edge("validate", "understanding")
    graph.add_edge("understanding", "understanding_graph")
    # 理解子图通过 needs_web_research 决定是否进入可选的联网检索分支。
    graph.add_conditional_edges(
        "understanding_graph",
        route_research,
        {"web_research": "web_research", "task_type": "task_type"},
    )
    graph.add_edge("web_research", "web_research_graph")
    graph.add_edge("web_research_graph", "task_type")
    graph.add_node("task_type", lambda _state: {})
    # 完成课程理解和可选资料补充后，只路由到一个角色对应的业务子图。
    graph.add_conditional_edges(
        "task_type",
        route_task_type,
        {"student_review": "student_review", "teacher_prep": "teacher_prep"},
    )
    graph.add_edge("student_review", "student_review_graph")
    graph.add_edge("teacher_prep", "teacher_prep_graph")
    graph.add_edge("student_review_graph", "final_output")
    graph.add_edge("teacher_prep_graph", "final_output")
    graph.add_edge("final_output", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
