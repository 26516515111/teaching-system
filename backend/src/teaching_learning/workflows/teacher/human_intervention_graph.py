"""Teacher confirmation and final revision instruction graph."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from teaching_learning.workflows.common.contracts.events import ResumeEvent


class HumanInterventionState(BaseModel):
    """教师人工确认状态：输入被拒草稿，输出接受或继续修改的明确动作。"""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    task_id: UUID
    actor_id: UUID
    version_id: UUID
    original_lesson_plan: dict[str, object]
    approval_feedback: str
    teacher_action: Literal["approve_without_change", "request_revision"] | None = None
    final_feedback: str | None = None
    resume_event_id: UUID | None = None
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["waiting", "completed", "failed"] = "waiting"


def await_teacher_action(state: HumanInterventionState) -> dict[str, object]:
    # 输入版本和审批反馈并暂停；恢复输出教师动作；下一跳完成或进入修订。
    raw = interrupt(
        {
            "kind": "teacher_confirmation_required",
            "thread_id": state.thread_id,
            "task_id": str(state.task_id),
            "version_id": str(state.version_id),
            "approval_feedback": state.approval_feedback,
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
        event_type="teacher_confirmation",
        processed_event_ids=state.processed_event_ids,
    ):
        return {"status": "waiting"}
    action = event.payload.get("action")
    if action not in {"approve_without_change", "request_revision"}:
        return {"status": "waiting"}
    feedback = event.payload.get("feedback")
    if action == "request_revision" and not isinstance(feedback, str):
        return {"status": "waiting"}
    return {
        "teacher_action": action,
        "final_feedback": feedback,
        "resume_event_id": event.event_id,
        "processed_event_ids": [*state.processed_event_ids, event.event_id],
        "status": "completed",
    }


def route_human_action(
    state: HumanInterventionState,
) -> Literal["finalize", "revise"]:
    # 输入教师动作，输出完成/修订路由；下一跳由上层教学计划图装配。
    return "finalize" if state.teacher_action == "approve_without_change" else "revise"


def build_human_intervention_graph():  # type: ignore[no-untyped-def]
    graph = StateGraph(HumanInterventionState)
    graph.add_node("await_teacher_action", await_teacher_action)
    graph.add_edge(START, "await_teacher_action")
    graph.add_edge("await_teacher_action", END)
    return graph.compile()
