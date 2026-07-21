"""Durable, dependency-injected teacher preparation LangGraph subgraph."""

from __future__ import annotations

import warnings
from typing import Any

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.workflows.teacher_nodes import (
    TeacherContentGenerator,
    TeacherMaterialPersistence,
    await_approval,
    finish_attention,
    generate_teacher_content,
    inspect_quality,
    make_generate_node,
    make_persist_node,
    route_after_approval,
    route_after_quality,
)
from teaching_learning.workflows.teacher_state import TeacherPreparationState


def build_teacher_preparation_graph(
    persistence: TeacherMaterialPersistence,
    *,
    checkpointer: Any | None = None,
    generator: TeacherContentGenerator = generate_teacher_content,
) -> Any:
    """Compile teacher preparation with injectable async boundaries."""

    graph = StateGraph(TeacherPreparationState)
    generate_node: Any = make_generate_node(generator)
    persist_node: Any = make_persist_node(persistence)
    graph.add_node("generate", generate_node)
    graph.add_node("quality", inspect_quality)
    graph.add_node("persist", persist_node)
    graph.add_node("approval", await_approval)
    graph.add_node("needs_attention", finish_attention)
    graph.add_edge(START, "generate")
    graph.add_edge("generate", "quality")
    graph.add_conditional_edges(
        "quality",
        route_after_quality,
        {
            "generate": "generate",
            "persist": "persist",
            "needs_attention": "needs_attention",
        },
    )
    graph.add_edge("persist", "approval")
    graph.add_conditional_edges(
        "approval",
        route_after_approval,
        {
            "approval": "approval",
            "generate": "generate",
            "approved": END,
            "needs_attention": "needs_attention",
        },
    )
    graph.add_edge("needs_attention", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
