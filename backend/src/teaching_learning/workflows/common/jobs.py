"""Role-neutral delivery and outbox worker adapters."""

from __future__ import annotations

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
) -> object:
    """Invoke a graph without coupling the worker adapter to either role."""

    return await runner.invoke(
        profile=profile,
        task_input=task_input,
        thread_id=thread_id,
    )


OutboxItem = TypeVar("OutboxItem")


def publish_outbox_batch(
    items: Iterable[OutboxItem],
    *,
    publish: Callable[[OutboxItem], None],
    mark_published: Callable[[OutboxItem], None],
) -> int:
    """Publish and mark a selected outbox batch in deterministic order."""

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
