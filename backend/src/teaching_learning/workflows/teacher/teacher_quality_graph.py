"""Independent lesson-plan quality inspection graph."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field


class TeacherQualityState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_plan: dict[str, object]
    version_id: UUID
    score: float | None = None
    issues: list[str] = Field(default_factory=list)
    feedback: list[str] = Field(default_factory=list)
    retry_count: int = 0
    status: Literal["pending", "passed", "retryable", "needs_attention"] = "pending"
    error_code: str | None = None


def inspect_quality(state: TeacherQualityState) -> dict[str, object]:
    issues = [
        field
        for field in ("title", "objectives", "sections", "citations")
        if not state.lesson_plan.get(field)
    ]
    if not issues:
        return {"score": 1.0, "issues": [], "status": "passed"}
    if state.retry_count < 2:
        return {
            "score": 0.5,
            "issues": issues,
            "feedback": [f"missing_{field}" for field in issues],
            "retry_count": state.retry_count + 1,
            "status": "retryable",
        }
    return {
        "score": 0.0,
        "issues": issues,
        "status": "needs_attention",
        "error_code": "lesson_quality_failed",
    }


def route_quality(
    state: TeacherQualityState,
) -> Literal["passed", "retryable", "attention"]:
    if state.status == "passed":
        return "passed"
    if state.status == "retryable":
        return "retryable"
    return "attention"


def build_teacher_quality_graph():  # type: ignore[no-untyped-def]
    graph = StateGraph(TeacherQualityState)
    graph.add_node("inspect_quality", inspect_quality)
    graph.add_edge(START, "inspect_quality")
    graph.add_edge("inspect_quality", END)
    return graph.compile()
