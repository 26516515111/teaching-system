"""Durable, dependency-injected student review LangGraph subgraph."""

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

from teaching_learning.workflows.legacy.student_nodes import (
    StudentContentGenerator,
    StudentReviewPersistence,
    await_answer,
    await_approval,
    finish_attention,
    generate_student_content,
    make_generate_node,
    route_after_answer,
    route_after_approval,
)
from teaching_learning.workflows.legacy.student_state import StudentReviewState


def build_student_review_graph(
    persistence: StudentReviewPersistence,
    *,
    checkpointer: Any | None = None,
    generator: StudentContentGenerator = generate_student_content,
) -> Any:
    """Compile S7 with in-memory or future durable checkpoint persistence."""

    # 学生子图是可恢复的状态机：先生成复习内容，再等待答题评分，
    # 最后等待审批；错误率过高时回到生成节点进行补救。
    graph = StateGraph(StudentReviewState)
    generate_node: Any = make_generate_node(persistence, generator)
    graph.add_node("generate", generate_node)
    graph.add_node("answer", await_answer)
    graph.add_node("approval", await_approval)
    graph.add_node("needs_attention", finish_attention)
    graph.add_edge(START, "generate")
    graph.add_edge("generate", "answer")
    # 答题事件可能进入审批、再次生成补救内容或终止关注状态；
    # 无效恢复事件会继续停留在当前 interrupt 节点。
    graph.add_conditional_edges(
        "answer",
        route_after_answer,
        {
            "answer": "answer",
            "generate": "generate",
            "approval": "approval",
            "needs_attention": "needs_attention",
        },
    )
    # 审批通过时结束子图；审批拒绝时在限定次数内回到生成节点，
    # 超过修订预算后进入 needs_attention，避免无限循环。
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
