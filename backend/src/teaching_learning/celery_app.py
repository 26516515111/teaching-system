"""Celery configuration with late acknowledgements and delivery-safe retries."""

import asyncio
from datetime import timedelta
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
        },
        "reconcile-agent-memory": {
            "task": "teaching_learning.reconcile_agent_memory",
            "schedule": 300.0,
        },
        "cleanup-agent-memory": {
            "task": "teaching_learning.cleanup_agent_memory",
            "schedule": 3600.0,
        },
    },
)


@celery_app.task(
    name="teaching_learning.run_task",
    acks_late=True,
    reject_on_worker_lost=True,
)  # type: ignore[untyped-decorator]
def run_task_message(task_id: str, delivery_id: str) -> None:
    """Execute a fresh task through Task 13's PostgreSQL runner."""

    # Celery 只负责传递任务 ID；真正的图构建、checkpoint 打开和执行由 jobs.py 完成。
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

    # 恢复任务必须使用数据库 outbox 生成的事件，而不是直接信任前端提交的数据。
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


@celery_app.task(
    name="teaching_learning.rerun_task_after_manual_review",
    acks_late=True,
    reject_on_worker_lost=True,
)  # type: ignore[untyped-decorator]
def rerun_task_after_manual_review_message(
    task_id: str, delivery_id: str, envelope: dict[str, object]
) -> None:
    """Rerun a terminal task with persisted human review feedback."""

    # 人工复核重新派发的是原任务的新 delivery，反馈通过 envelope 注入原工作流状态。
    from teaching_learning.workflows.jobs import (
        ManualReviewEnvelope,
        postgres_runner,
        run_delivery,
    )

    async def execute() -> None:
        async with postgres_runner() as runner:
            await run_delivery(
                UUID(task_id),
                UUID(delivery_id),
                runner=runner,
                manual_review=ManualReviewEnvelope.model_validate(envelope),
            )

    asyncio.run(execute())


@celery_app.task(name="teaching_learning.dispatch_outboxes")  # type: ignore[untyped-decorator]
def dispatch_outboxes() -> int:
    """Publish new tasks and approval resumes using locked outbox batches."""

    # 定时派发器扫描事务 outbox，将数据库中已经提交的事件可靠地投递到 Celery。
    from teaching_learning.db import utc_now
    from teaching_learning.memory.outbox import dispatch_memory_work
    from teaching_learning.tasks.events import ResumeEnvelope
    from teaching_learning.workflows.jobs import (
        dispatch_attempt_resume_pending,
        dispatch_manual_review_resume_pending,
        dispatch_pending,
        dispatch_resume_pending,
        dispatch_wrong_book_selection_pending,
        recover_stale_queued,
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

    def publish_manual_review(
        task_id: object, delivery_id: object, envelope: object
    ) -> None:
        from teaching_learning.workflows.jobs import ManualReviewEnvelope

        validated = ManualReviewEnvelope.model_validate(envelope)
        celery_app.send_task(
            "teaching_learning.rerun_task_after_manual_review",
            args=[
                str(task_id),
                str(delivery_id),
                validated.model_dump(mode="json"),
            ],
        )

    async def execute() -> int:
        fresh = await dispatch_pending(publish_task)
        recovered = await recover_stale_queued(
            publish_task,
            stale_before=utc_now() - timedelta(seconds=settings.queue_recovery_seconds),
        )
        resumes = await dispatch_resume_pending(publish_resume)
        attempts = await dispatch_attempt_resume_pending(publish_resume)
        manual_reviews = await dispatch_manual_review_resume_pending(
            publish_manual_review
        )
        wrong_book = await dispatch_wrong_book_selection_pending(publish_resume)
        memory = await dispatch_memory_work(
            lambda outbox_id: celery_app.send_task(
                "teaching_learning.process_memory_work", args=[str(outbox_id)]
            )
        )
        return (
            fresh
            + recovered
            + resumes
            + attempts
            + manual_reviews
            + wrong_book
            + memory
        )

    return asyncio.run(execute())


@celery_app.task(name="teaching_learning.process_pending_documents")  # type: ignore[untyped-decorator]
def process_pending_documents_message() -> int:
    """Consume documents that were durably stored in the pending state."""

    from teaching_learning.providers.runtime import embedding_provider, object_storage
    from teaching_learning.workflows.jobs import process_pending_documents

    return asyncio.run(
        process_pending_documents(
            storage=object_storage(settings),
            embedding_provider=embedding_provider(settings),
        )
    )


@celery_app.task(
    name="teaching_learning.process_memory_work",
    acks_late=True,
    reject_on_worker_lost=True,
)  # type: ignore[untyped-decorator]
def process_memory_work_message(outbox_id: str) -> None:
    from teaching_learning.memory.jobs import process_memory_work

    asyncio.run(process_memory_work(UUID(outbox_id)))


@celery_app.task(name="teaching_learning.reconcile_agent_memory")  # type: ignore[untyped-decorator]
def reconcile_agent_memory_message() -> int:
    from teaching_learning.memory.jobs import reconcile_agent_memory

    return asyncio.run(reconcile_agent_memory())


@celery_app.task(name="teaching_learning.cleanup_agent_memory")  # type: ignore[untyped-decorator]
def cleanup_agent_memory_message() -> int:
    from teaching_learning.memory.jobs import cleanup_agent_memory

    return asyncio.run(cleanup_agent_memory())
