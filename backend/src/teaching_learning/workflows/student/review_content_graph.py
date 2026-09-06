"""Student review-material capability composed from existing stable graphs."""

from __future__ import annotations

import inspect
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
from teaching_learning.workflows.common.contracts.exercises import CourseContextLoader
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
)
from teaching_learning.workflows.student.review_agent import (
    ReviewGenerator,
    deterministic_review_generator,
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
    evidence_snapshot: list[dict[str, object]] = Field(default_factory=list)
    tool_audit: list[dict[str, object]] = Field(default_factory=list)
    source_sections: list[dict[str, str]] = Field(default_factory=list)
    prompt_messages: list[dict[str, object]] = Field(default_factory=list)
    search_enabled: bool = False
    search_query: str = ""
    search_results: list[dict[str, object]] = Field(default_factory=list)
    learning_goal: str = "Review Material"
    review_content: dict[str, object] | None = None
    generation_attempts: int = 0
    approved_version_id: UUID | None = None
    feedback: str | None = None
    revision_count: int = 0
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal[
        "pending", "waiting", "revising", "completed", "cancelled", "failed"
    ] = "pending"
    error_code: str | None = None


async def review_agent(
    state: ReviewMaterialState,
    *,
    search_tool: Callable[[str], Any] | None = None,
    context_loader: CourseContextLoader | None = None,
    generator: ReviewGenerator = deterministic_review_generator,
    profile_reader: Callable[..., Any] | None = None,
) -> dict[str, object]:
    """Retrieve within trusted state and generate an unpersisted review draft."""

    evidence = state.evidence_snapshot or state.context_chunks
    if not evidence and state.source_sections:
        evidence = [dict(item) for item in state.source_sections]
    audit: list[dict[str, object]] = []
    if not evidence and context_loader is not None:
        evidence = await context_loader(
            course_id=state.course_id,
            material_ids=state.material_ids,
            knowledge_point_ids=state.knowledge_point_ids,
        )
        audit.append({"tool_name": "course_rag_tool", "result_count": len(evidence)})
    if not evidence:
        return {
            "status": "failed",
            "error_code": "course_evidence_not_found",
            "generation_attempts": state.generation_attempts + 1,
        }

    search_results: list[dict[str, object]] = []
    learning_profile: object = "未提供学习画像"
    if profile_reader is not None:
        profile = profile_reader(
            actor_id=state.actor_id,
            course_id=state.course_id,
            knowledge_points=[],
        )
        learning_profile = await profile if inspect.isawaitable(profile) else profile
        if isinstance(learning_profile, BaseModel):
            learning_profile = learning_profile.model_dump(mode="json")
        result_count = (
            len(learning_profile.get("knowledge_points", []))
            if isinstance(learning_profile, dict)
            else 0
        )
        audit.append(
            {
                "tool_name": "student_learning_profile_tool",
                "result_count": result_count,
                "snapshot_version": (
                    learning_profile.get("snapshot_version")
                    if isinstance(learning_profile, dict)
                    else None
                ),
            }
        )
    if search_tool is not None and state.search_enabled and state.search_query.strip():
        result = search_tool(state.search_query.strip())
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, list):
            search_results = [item for item in result if isinstance(item, dict)]
        audit.append({"tool_name": "search_tool", "result_count": len(search_results)})

    prompt_messages = [
        {
            "role": "system",
            "content": (
                "你是学生复习 Agent。仅使用 RAG 返回的课程证据，输出结构化 JSON。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"学习目标：{state.learning_goal}\n"
                f"课程证据：{state.context_chunks}\n"
                f"搜索证据：{search_results}"
            ),
        },
    ]

    content = await generator(
        learning_goal=state.learning_goal,
        retrieval_scope=str(state.knowledge_point_ids or "全部课程资料"),
        selected_documents=[str(item) for item in state.material_ids],
        evidence=[*evidence, *search_results],
        learning_profile=learning_profile,
        revision_feedback=state.feedback or "",
    )
    return {
        "prompt_messages": prompt_messages,
        "search_results": search_results,
        "evidence_snapshot": evidence,
        "tool_audit": [*state.tool_audit, *audit],
        "review_content": content.model_dump(mode="json"),
        "generation_attempts": state.generation_attempts + 1,
        "status": "pending",
        "error_code": None,
    }


# Kept as compatibility aliases for callers that imported the old helpers.
generate_review_content = review_agent
review_agent_with_rag = review_agent


def validate_review_content(state: ReviewMaterialState) -> dict[str, object]:
    # 输入复习草稿，输出校验状态；下一跳仅在合法时持久化版本。
    try:
        content = StudentReviewContent.model_validate(state.review_content)
    except ValidationError:
        return {"status": "failed", "error_code": "review_content_invalid"}
    return {
        "review_content": content.model_dump(mode="json"),
        "status": "pending",
        "error_code": None,
    }


def route_review_validation(
    state: ReviewMaterialState,
) -> Literal["persist", "retry", "fail"]:
    if state.status != "failed":
        return "persist"
    return "retry" if state.generation_attempts < 2 else "fail"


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
            evidence={
                "evidence_snapshot": state.evidence_snapshot,
                "tool_audit": state.tool_audit,
            },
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


def build_review_material_graph(
    persistence: ReviewMaterialPersistence,
    *,
    search_tool: Callable[[str], Any] | None = None,
    context_loader: CourseContextLoader | None = None,
    generator: ReviewGenerator = deterministic_review_generator,
    profile_reader: Callable[..., Any] | None = None,
) -> Any:
    graph = StateGraph(ReviewMaterialState)

    async def run_review_agent(state: ReviewMaterialState) -> dict[str, object]:
        return await review_agent(
            state,
            search_tool=search_tool,
            context_loader=context_loader,
            generator=generator,
            profile_reader=profile_reader,
        )

    graph.add_node("review_agent", run_review_agent)
    graph.add_node("validate_review_content", validate_review_content)
    graph.add_node(
        "persist_review_version",
        cast(Any, make_persist_review_material(persistence)),
    )
    graph.add_node("await_review_approval", await_review_approval)
    graph.add_node("persist_review_material", lambda _state: {"status": "completed"})
    graph.add_node("cancel_review_material", lambda _state: {"status": "cancelled"})
    graph.add_node(
        "fail_review_generation",
        lambda state: {
            "status": "failed",
            "error_code": state.error_code or "review_content_invalid",
        },
    )
    graph.add_edge(START, "review_agent")
    graph.add_edge("review_agent", "validate_review_content")
    graph.add_conditional_edges(
        "validate_review_content",
        route_review_validation,
        {
            "persist": "persist_review_version",
            "retry": "review_agent",
            "fail": "fail_review_generation",
        },
    )
    graph.add_edge("persist_review_version", "await_review_approval")
    graph.add_conditional_edges(
        "await_review_approval",
        route_review_action,
        {
            "complete": "persist_review_material",
            "revise": "review_agent",
            "cancel": "cancel_review_material",
            "wait": "await_review_approval",
        },
    )
    graph.add_edge("persist_review_material", END)
    graph.add_edge("cancel_review_material", END)
    graph.add_edge("fail_review_generation", END)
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
    """Compile review generation with optional search owned by the Agent node.

    ``understanding_graph`` and ``research_graph`` remain accepted for assembly
    compatibility, but they are no longer separate graph nodes. The review
    Agent decides whether to call the search tool inside its own execution.
    """

    del understanding_graph, research_graph

    # Return the capability graph directly so the parent graph's xray rendering
    # exposes the Agent, validation, interrupt, and persistence nodes instead of
    # hiding them behind a start/end-only wrapper node.
    del checkpointer
    return review_graph
