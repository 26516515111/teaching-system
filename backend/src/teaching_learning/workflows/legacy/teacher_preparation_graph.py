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

from teaching_learning.workflows.legacy.teacher_nodes import (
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
from teaching_learning.workflows.legacy.teacher_state import TeacherPreparationState


def build_teacher_preparation_graph(
    persistence: TeacherMaterialPersistence,
    *,
    checkpointer: Any | None = None,
    generator: TeacherContentGenerator = generate_teacher_content,
    llm_invoked: bool = False,
) -> Any:
    """Compile teacher preparation with injectable async boundaries."""

    # 教师备课将生成、确定性质量检查、持久化和人工审批拆成独立边界，
    # 这样每个阶段都能基于 checkpoint 安全恢复。
    graph = StateGraph(TeacherPreparationState)
    generate_node: Any = make_generate_node(generator, llm_invoked=llm_invoked)
    persist_node: Any = make_persist_node(persistence)
    graph.add_node("generate", generate_node)
    graph.add_node("quality", inspect_quality)
    graph.add_node("persist", persist_node)
    graph.add_node("approval", await_approval)
    graph.add_node("needs_attention", finish_attention)
    graph.add_edge(START, "generate")
    graph.add_edge("generate", "quality")
    # 质量检查失败时最多回到生成节点重试一次；
    # 继续失败则转入人工处理，避免图无限循环。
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
    # 审批拒绝会把反馈回传给生成节点；审批通过则携带 approved version
    # 结束教师备课子图。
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
