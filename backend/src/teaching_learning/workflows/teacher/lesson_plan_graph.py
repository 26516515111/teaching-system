"""Teacher lesson-plan capability composed from focused existing graphs."""

from __future__ import annotations

import warnings
from typing import Any, Literal
from uuid import UUID

from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
from pydantic import BaseModel, ConfigDict, Field

with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message="The default value of `allowed_objects` will change.*",
        category=LangChainPendingDeprecationWarning,
    )
    from langgraph.graph import END, START, StateGraph

from teaching_learning.workflows.common.contracts.exercises import CourseContextLoader
from teaching_learning.workflows.teacher.teacher_state import TeacherParentState


class LessonPlanState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    source_chunks: list[dict[str, object]]
    web_sources: list[dict[str, object]] = Field(default_factory=list)
    merged_context: list[dict[str, object]] = Field(default_factory=list)
    topic: str
    learning_objectives: list[str] = Field(default_factory=list)
    lesson_plan: dict[str, object] | None = None
    version_id: UUID | None = None
    generation_attempt: int = 0
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None


def route_search(state: TeacherParentState) -> Literal["search", "lesson_plan"]:
    """Only use web research after an explicit teacher search request."""

    enabled = state.get("search_enabled", False)
    query = state.get("search_query", "")
    return "search" if enabled and query.strip() else "lesson_plan"


def build_lesson_plan_graph(
    *,
    context_loader: CourseContextLoader | None = None,
    understanding_graph: Any,
    research_graph: Any,
    lesson_plan_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """Compile lesson preparation without coupling it to exercise workflows."""

    async def plan_agent(
        state: TeacherParentState,
    ) -> dict[str, object]:
        # 输入教师选择的资料 ID，输出 understanding_graph 使用的课程片段；
        # 未选择资料时保留用户填写的参考内容，下一跳仍为课程理解。
        raw_material_ids = state.get("material_ids", [])
        if not raw_material_ids:
            return {}
        if context_loader is None:
            raise ValueError("lesson_context_loader_required")
        chunks = await context_loader(
            course_id=UUID(state["course_id"]),
            material_ids=[UUID(item) for item in raw_material_ids],
            knowledge_point_ids=[],
        )
        return {
            "course_chunks": [
                {
                    "text": str(chunk.get("body", "")),
                    "source": str(chunk.get("heading", "课程资料")),
                }
                for chunk in chunks
                if str(chunk.get("body", "")).strip()
            ]
        }

    graph = StateGraph(TeacherParentState)
    graph.add_node("plan_agent", plan_agent)
    graph.add_node("understanding_graph", understanding_graph)
    graph.add_node("research_graph", research_graph)
    graph.add_node("lesson_plan_graph", lesson_plan_graph)
    graph.add_edge(START, "plan_agent")
    graph.add_edge("plan_agent", "understanding_graph")
    graph.add_conditional_edges(
        "understanding_graph",
        route_search,
        {"search": "research_graph", "lesson_plan": "lesson_plan_graph"},
    )
    graph.add_edge("research_graph", "lesson_plan_graph")
    graph.add_edge("lesson_plan_graph", END)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The default value of `allowed_objects` will change.*",
            category=LangChainPendingDeprecationWarning,
        )
        return graph.compile(checkpointer=checkpointer)
