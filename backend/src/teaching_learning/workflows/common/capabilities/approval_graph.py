"""Reusable interrupt-based approval capability."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from teaching_learning.workflows.common.contracts.events import ResumeEvent


class ApprovalState(BaseModel):
    """审批状态：输入内容版本，输出经身份和幂等校验的审批决定。"""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    task_id: UUID
    actor_id: UUID
    version_id: UUID
    content_type: str
    decision: Literal["approved", "rejected", "cancelled"] | None = None
    feedback: str | None = None
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "waiting", "approved", "rejected", "cancelled"] = (
        "pending"
    )


def await_approval(state: ApprovalState) -> dict[str, object]:
    # 输入待审批版本并暂停；恢复输出审批决定；下一跳由调用方按决定路由。
    raw = interrupt(
        {
            "kind": "approval_required",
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
    decision = event.payload.get("decision")
    if decision not in {"approved", "rejected", "cancelled"}:
        return {"status": "waiting"}
    return {
        "decision": decision,
        "feedback": event.payload.get("feedback"),
        "processed_event_ids": [*state.processed_event_ids, event.event_id],
        "status": decision,
    }


def build_approval_graph():  # type: ignore[no-untyped-def]
    graph = StateGraph(ApprovalState)
    graph.add_node("await_approval", await_approval)
    graph.add_edge(START, "await_approval")
    graph.add_edge("await_approval", END)
    return graph.compile()
