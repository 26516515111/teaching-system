"""Role-neutral delivery and outbox worker adapters."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from typing import Literal, Protocol, TypeVar


class WorkflowDeliveryRunner(Protocol):
    """Minimal runner contract required by a workflow delivery worker."""

    async def invoke(
        self,
        *,
        profile: dict[str, object],
        task_input: dict[str, object],
        thread_id: str,
        branch_id: str | None = None,
        semantic_snapshot: dict[str, object] | None = None,
        retrieved_episodes: list[dict[str, object]] | None = None,
    ) -> object: ...

    async def resume(
        self,
        resume_payload: dict[str, object],
        *,
        thread_id: str,
        role: Literal["student", "teacher"] | None = None,
        architecture_version: int | None = None,
    ) -> object: ...


async def run_workflow_delivery(
    runner: WorkflowDeliveryRunner,
    *,
    profile: dict[str, object],
    task_input: dict[str, object],
    thread_id: str,
    branch_id: str | None = None,
    semantic_snapshot: dict[str, object] | None = None,
    retrieved_episodes: list[dict[str, object]] | None = None,
) -> object:
    """输入角色资料和任务快照，输出图结果；下一跳由 delivery 持久化公开状态。"""

    invoke_kwargs: dict[str, object] = {
        "profile": profile,
        "task_input": task_input,
        "thread_id": thread_id,
        "branch_id": branch_id,
        "semantic_snapshot": semantic_snapshot,
        "retrieved_episodes": retrieved_episodes,
    }
    parameters = inspect.signature(runner.invoke).parameters
    if not any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    ):
        invoke_kwargs = {
            key: value for key, value in invoke_kwargs.items() if key in parameters
        }
    return await runner.invoke(**invoke_kwargs)  # type: ignore[arg-type]


OutboxItem = TypeVar("OutboxItem")


def publish_outbox_batch(
    items: Iterable[OutboxItem],
    *,
    publish: Callable[[OutboxItem], None],
    mark_published: Callable[[OutboxItem], None],
) -> int:
    """输入锁定的 outbox 行，输出发布数量；成功项下一跳标记为 published。"""

    sent = 0
    for item in items:
        publish(item)
        mark_published(item)
        sent += 1
    return sent


__all__ = [
    "WorkflowDeliveryRunner",
    "publish_outbox_batch",
    "run_workflow_delivery",
]
