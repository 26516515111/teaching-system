"""Student review-material capability composed from existing stable graphs."""

from __future__ import annotations

import warnings
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol, cast
from uuid import UUID

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.common.contracts.events import ResumeEvent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
)
from teaching_learning.workflows.student.student_state import StudentParentState


class ReviewMaterialPersistence(Protocol):
    async def create_version(
        self,
        *,
        task_id: UUID,
        parent_version_id: UUID | None,
        content_type: ContentType,
        content: StudentReviewContent,
        evidence: dict[str, JsonValue] | None,
        rejection_feedback: str | None,
    ) -> UUID: ...


class ReviewMaterialState(BaseModel):
    """复习资料状态：输入课程上下文，输出版本、审批结果或修订反馈。"""
    model_config = ConfigDict(extra="forbid")

    thread_id: str
    task_id: UUID
    course_id: UUID
    actor_id: UUID
    version_id: UUID | None = None
    material_ids: list[UUID] = Field(default_factory=list)
    knowledge_point_ids: list[UUID] = Field(default_factory=list)
    context_chunks: list[dict[str, object]] = Field(default_factory=list)
    source_sections: list[dict[str, str]] = Field(default_factory=list)
    learning_goal: str = "Review Material"
    review_content: dict[str, object] | None = None
    approved_version_id: UUID | None = None
    feedback: str | None = None
    revision_count: int = 0
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal[
        "pending", "waiting", "revising", "completed", "cancelled", "failed"
    ] = "pending"
    error_code: str | None = None


def generate_review_content(state: ReviewMaterialState) -> dict[str, object]:
    # 输入课程片段和修订反馈，输出严格复习草稿；下一跳校验内容结构。
    sections = state.source_sections or [
        {
            "heading": "Selected context",
            "body": "Review the selected course evidence.",
        }
    ]
    if state.feedback:
        sections = [
            *sections,
            {"heading": "Revision feedback", "body": state.feedback},
        ]
    content = {
        "audience": "student",
        "title": state.learning_goal,
        "sections": sections,
    }
    return {"review_content": content, "status": "pending"}


def validate_review_content(state: ReviewMaterialState) -> dict[str, object]:
    # 输入复习草稿，输出校验状态；下一跳仅在合法时持久化版本。
    if not state.review_content or not state.review_content.get("sections"):
        return {"status": "failed", "error_code": "review_content_invalid"}
    return {"status": "pending"}


def make_persist_review_material(
    persistence: ReviewMaterialPersistence,
) -> Callable[[ReviewMaterialState], Awaitable[dict[str, object]]]:
    async def persist(state: ReviewMaterialState) -> dict[str, object]:
        if state.review_content is None:
            return {"status": "failed", "error_code": "review_content_missing"}
        content = StudentReviewContent.model_validate(state.review_content)
        version_id = await persistence.create_version(
            task_id=state.task_id,
            parent_version_id=state.version_id,
            content_type=ContentType.STUDENT_REVIEW,
            content=content,
            evidence=None,
            rejection_feedback=state.feedback,
        )
        return {"version_id": version_id, "status": "waiting"}

    return persist


def await_review_approval(state: ReviewMaterialState) -> dict[str, object]:
    # 输入持久化版本并暂停；恢复输出批准或修订状态；下一跳完成或重新生成。
    if state.version_id is None:
        return {"status": "failed", "error_code": "review_version_missing"}
    raw = interrupt(
        {
            "kind": "review_approval_required",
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
        event_type="approval_decision",
        processed_event_ids=state.processed_event_ids,
    ):
        return {"status": "waiting"}
    update: dict[str, object] = {
        "processed_event_ids": [*state.processed_event_ids, event.event_id]
    }
    decision = event.payload.get("decision")
    feedback = event.payload.get("feedback")
    if decision == "approved":
        return {
            **update,
            "approved_version_id": state.version_id,
            "status": "completed",
        }
    if decision == "rejected" and isinstance(feedback, str) and feedback.strip():
        return {
            **update,
            "feedback": feedback.strip(),
            "revision_count": state.revision_count + 1,
            "status": "revising",
        }
    return {"status": "waiting"}


def route_review_action(
    state: ReviewMaterialState,
) -> Literal["complete", "revise", "cancel", "wait"]:
    # 输入审批恢复状态，输出完成/修订/取消/等待路由；下一跳保持单一业务动作。
    if state.status == "completed":
        return "complete"
    if state.status == "revising":
        return "revise"
    if state.status == "cancelled":
        return "cancel"
    return "wait"


def build_review_material_graph(persistence: ReviewMaterialPersistence) -> Any:
    graph = StateGraph(ReviewMaterialState)
    graph.add_node("generate_review_content", generate_review_content)
    graph.add_node("validate_review_content", validate_review_content)
    graph.add_node(
        "persist_review_version",
        cast(Any, make_persist_review_material(persistence)),
    )
    graph.add_node("await_review_approval", await_review_approval)
    graph.add_node("persist_review_material", lambda _state: {"status": "completed"})
    graph.add_node("cancel_review_material", lambda _state: {"status": "cancelled"})
    graph.add_edge(START, "generate_review_content")
    graph.add_edge("generate_review_content", "validate_review_content")
    graph.add_edge("validate_review_content", "persist_review_version")
    graph.add_edge("persist_review_version", "await_review_approval")
    graph.add_conditional_edges(
        "await_review_approval",
        route_review_action,
        {
            "complete": "persist_review_material",
            "revise": "generate_review_content",
            "cancel": "cancel_review_material",
            "wait": "await_review_approval",
        },
    )
    graph.add_edge("persist_review_material", END)
    graph.add_edge("cancel_review_material", END)
    return graph.compile()


def route_review_search(state: StudentParentState) -> Literal["search", "review"]:
    """Keep web research opt-in; retrieval remains course-context based."""

    # 输入显式联网开关和查询，输出检索/复习路由；默认下一跳直接使用课程上下文。
    enabled = state.get("search_enabled", False)
    query = state.get("search_query", "")
    return "search" if enabled and query.strip() else "review"


def build_review_content_graph(
    *,
    understanding_graph: Any,
    research_graph: Any,
    review_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """Compile review generation and approval independently of other student modes."""

    graph = StateGraph(StudentParentState)
    graph.add_node("understanding_graph", understanding_graph)
    graph.add_node("research_graph", research_graph)
    graph.add_node("review_graph", review_graph)
    graph.add_edge(START, "understanding_graph")
    graph.add_conditional_edges(
        "understanding_graph",
        route_review_search,
        {"search": "research_graph", "review": "review_graph"},
    )
    graph.add_edge("research_graph", "review_graph")
    graph.add_edge("review_graph", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
