"""Student-controlled wrong-question persistence boundary."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, model_validator

WrongQuestionSaver = Callable[[UUID, UUID, list[UUID]], Awaitable[list[UUID]]]


class WrongBookState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: UUID
    task_id: UUID
    wrong_question_ids: list[UUID] = Field(default_factory=list)
    selection: Literal["all", "partial", "none"] = "none"
    selected_wrong_question_ids: list[UUID] = Field(default_factory=list)
    saved_wrong_question_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "completed", "failed"] = "pending"

    @model_validator(mode="after")
    def validate_selection(self) -> "WrongBookState":
        if self.selection == "partial" and not self.selected_wrong_question_ids:
            raise ValueError("wrong_question_selection_required")
        if not set(self.selected_wrong_question_ids).issubset(
            set(self.wrong_question_ids)
        ):
            raise ValueError("invalid_wrong_question_selection")
        return self


def build_wrong_book_graph(saver: WrongQuestionSaver):  # type: ignore[no-untyped-def]
    async def save(state: WrongBookState) -> dict[str, object]:
        # 输入已经过恢复事件校验的选择；输出实际保存 ID；下一跳结束错题子图。
        selected = (
            state.wrong_question_ids
            if state.selection == "all"
            else state.selected_wrong_question_ids
            if state.selection == "partial"
            else []
        )
        if not selected:
            return {"saved_wrong_question_ids": [], "status": "completed"}
        saved = await saver(state.actor_id, state.task_id, selected)
        return {"saved_wrong_question_ids": saved, "status": "completed"}

    graph = StateGraph(WrongBookState)
    graph.add_node("save_selected_wrong_questions", save)
    graph.add_edge(START, "save_selected_wrong_questions")
    graph.add_edge("save_selected_wrong_questions", END)
    return graph.compile()
