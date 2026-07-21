"""Celery configuration with late acknowledgements and delivery-safe retries."""

import asyncio
from uuid import UUID

from celery import Celery  # type: ignore[import-untyped]

from teaching_learning.config import get_settings

settings = get_settings()
celery_app = Celery(
    "teaching_learning",
    broker=str(settings.redis_url),
    backend=str(settings.redis_url),
)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    beat_schedule={
        "dispatch-transactional-outboxes": {
            "task": "teaching_learning.dispatch_outboxes",
            "schedule": 1.0,
        }
    },
)


@celery_app.task(
    name="teaching_learning.run_task",
    acks_late=True,
    reject_on_worker_lost=True,
)  # type: ignore[untyped-decorator]
def run_task_message(task_id: str, delivery_id: str) -> None:
    """Execute a fresh task through Task 13's PostgreSQL runner."""

    from teaching_learning.workflows.jobs import postgres_runner, run_delivery

    async def execute() -> None:
        async with postgres_runner() as runner:
            await run_delivery(UUID(task_id), UUID(delivery_id), runner=runner)

    asyncio.run(execute())


@celery_app.task(
    name="teaching_learning.resume_task",
    acks_late=True,
    reject_on_worker_lost=True,
)  # type: ignore[untyped-decorator]
def resume_task_message(
    task_id: str, delivery_id: str, envelope: dict[str, object]
) -> None:
    """Resume a checkpointed task with a persisted event envelope."""

    from teaching_learning.tasks.events import ResumeEnvelope
    from teaching_learning.workflows.jobs import postgres_runner, run_delivery

    async def execute() -> None:
        async with postgres_runner() as runner:
            await run_delivery(
                UUID(task_id),
                UUID(delivery_id),
                runner=runner,
                resume=ResumeEnvelope.model_validate(envelope),
            )

    asyncio.run(execute())


@celery_app.task(name="teaching_learning.dispatch_outboxes")  # type: ignore[untyped-decorator]
def dispatch_outboxes() -> int:
    """Publish new tasks and approval resumes using locked outbox batches."""

    from teaching_learning.tasks.events import ResumeEnvelope
    from teaching_learning.workflows.jobs import (
        dispatch_attempt_resume_pending,
        dispatch_pending,
        dispatch_resume_pending,
    )

    def publish_task(task_id: object, delivery_id: object) -> None:
        celery_app.send_task(
            "teaching_learning.run_task", args=[str(task_id), str(delivery_id)]
        )

    def publish_resume(
        task_id: object, delivery_id: object, envelope: ResumeEnvelope
    ) -> None:
        celery_app.send_task(
            "teaching_learning.resume_task",
            args=[str(task_id), str(delivery_id), envelope.model_dump(mode="json")],
        )

    async def execute() -> int:
        fresh = await dispatch_pending(publish_task)
        resumes = await dispatch_resume_pending(publish_resume)
        attempts = await dispatch_attempt_resume_pending(publish_resume)
        return fresh + resumes + attempts

    return asyncio.run(execute())
