"""Deterministic self-exercise configuration guidance."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field


class ExerciseGuidanceState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_types: list[str] = Field(default_factory=list)
    difficulty: str = "medium"
    question_count: int = 10
    guidance: list[str] = Field(default_factory=list)


def advise(state: ExerciseGuidanceState) -> dict[str, object]:
    guidance: list[str] = []
    if not state.question_types:
        guidance.append("至少选择一种题型")
    if state.question_count > 20:
        guidance.append("题量较大，建议分批完成")
    if state.difficulty == "hard":
        guidance.append("高难度模式建议先复习相关知识点")
    return {"guidance": guidance}


def build_exercise_guidance_graph():  # type: ignore[no-untyped-def]
    graph = StateGraph(ExerciseGuidanceState)
    graph.add_node("advise", advise)
    graph.add_edge(START, "advise")
    graph.add_edge("advise", END)
    return graph.compile()
