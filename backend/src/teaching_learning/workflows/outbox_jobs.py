"""任务、审批、评分和错题恢复 outbox 的发布入口。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import Approval, ResumeOutboxEvent
from teaching_learning.assessments.models import (
    Answer,
    AssessmentAttempt,
    AttemptResumeOutbox,
    Task,
)
from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.shared.metrics import set_outbox_pending
from teaching_learning.tasks.events import (
    ResumeEnvelope,
    approval_resume_envelope,
    attempt_resume_envelope,
    wrong_book_selection_resume_envelope,
)
from teaching_learning.tasks.models import (
    ManualReviewResumeOutbox,
    TaskDispatchOutbox,
    WrongBookSelectionOutbox,
)
from teaching_learning.workflows.common.jobs import publish_outbox_batch

PublishDelivery = Callable[[UUID, UUID], None]
OutboxRow = TypeVar("OutboxRow")


class ManualReviewEnvelope(BaseModel):
    """重新运行终态 delivery 所需的持久化人工反馈。"""

    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    feedback: str = Field(min_length=1, max_length=4000)


async def _dispatch_outbox_rows(
    loader: Callable[[AsyncSession], Awaitable[list[OutboxRow]]],
    publish: Callable[[OutboxRow], None],
    mark_published: Callable[[OutboxRow], None],
) -> int:
    """统一 outbox 事务骨架，调用方只提供查询、信封发布和状态变更策略。"""

    async with get_sessionmaker()() as session:
        rows = await loader(session)
        sent = publish_outbox_batch(
            rows, publish=publish, mark_published=mark_published
        )
        await session.commit()
    return sent


async def recover_stale_queued(
    publish: PublishDelivery,
    *,
    stale_before: datetime,
    batch_size: int = 20,
) -> int:
    """重新发布超过期限但任务仍 queued 的原 delivery。"""

    sent = 0
    async with get_sessionmaker()() as session:
        rows = list(
            await session.scalars(
                select(TaskDispatchOutbox)
                .join(Task, Task.id == TaskDispatchOutbox.task_id)
                .where(
                    TaskDispatchOutbox.status == "published",
                    TaskDispatchOutbox.published_at <= stale_before,
                    Task.status == "queued",
                )
                .order_by(TaskDispatchOutbox.published_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for row in rows:
            try:
                publish(row.task_id, row.delivery_id)
            except Exception as error:
                row.attempts += 1
                row.last_error = (str(error) or error.__class__.__name__)[:4000]
            else:
                row.attempts += 1
                row.last_error = None
                row.published_at = utc_now()
                sent += 1
        await session.commit()
    return sent


async def dispatch_pending(publish: PublishDelivery, *, batch_size: int = 20) -> int:
    """锁定并发布新任务 outbox，delivery ID 保证重放安全。"""

    sent = 0
    async with get_sessionmaker()() as session:
        rows = list(
            await session.scalars(
                select(TaskDispatchOutbox)
                .where(TaskDispatchOutbox.status == "pending")
                .order_by(TaskDispatchOutbox.created_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for row in rows:
            try:
                publish(row.task_id, row.delivery_id)
            except Exception as error:
                row.attempts += 1
                row.last_error = (str(error) or error.__class__.__name__)[:4000]
            else:
                row.status = "published"
                row.attempts += 1
                row.last_error = None
                row.published_at = utc_now()
                sent += 1
        remaining = await session.scalar(
            select(func.count())
            .select_from(TaskDispatchOutbox)
            .where(TaskDispatchOutbox.status == "pending")
        )
        set_outbox_pending(int(remaining or 0))
        await session.commit()
    return sent


async def dispatch_resume_pending(
    publish: Callable[[UUID, UUID, ResumeEnvelope], None], *, batch_size: int = 20
) -> int:
    """发布审批恢复事件。"""

    async with get_sessionmaker()() as session:
        rows = list(
            (
                await session.execute(
                    select(ResumeOutboxEvent, Approval)
                    .join(Approval, Approval.id == ResumeOutboxEvent.approval_id)
                    .where(ResumeOutboxEvent.status == "pending")
                    .order_by(ResumeOutboxEvent.created_at)
                    .limit(batch_size)
                    .with_for_update(of=ResumeOutboxEvent, skip_locked=True)
                )
            ).tuples()
        )
        sent = publish_outbox_batch(
            rows,
            publish=lambda item: publish(
                item[0].task_id,
                uuid4(),
                approval_resume_envelope(item[0], item[1]),
            ),
            mark_published=lambda item: setattr(item[0], "status", "published"),
        )
        await session.commit()
    return sent


async def dispatch_attempt_resume_pending(
    publish: Callable[[UUID, UUID, ResumeEnvelope], None], *, batch_size: int = 20
) -> int:
    """发布评分完成恢复事件，并从服务端答案表计算错题 ID。"""

    async with get_sessionmaker()() as session:
        rows = list(
            (
                await session.execute(
                    select(AttemptResumeOutbox, AssessmentAttempt)
                    .join(
                        AssessmentAttempt,
                        AssessmentAttempt.id == AttemptResumeOutbox.attempt_id,
                    )
                    .where(AttemptResumeOutbox.status == "pending")
                    .order_by(AttemptResumeOutbox.created_at)
                    .limit(batch_size)
                    .with_for_update(of=AttemptResumeOutbox, skip_locked=True)
                )
            ).tuples()
        )
        attempt_ids = [item[1].id for item in rows]
        wrong_by_attempt: dict[UUID, list[UUID]] = {
            attempt_id: [] for attempt_id in attempt_ids
        }
        if attempt_ids:
            wrong_rows = (
                await session.execute(
                    select(Answer.attempt_id, Answer.exercise_id)
                    .where(
                        Answer.attempt_id.in_(attempt_ids),
                        Answer.score < Answer.possible,
                    )
                    .order_by(Answer.attempt_id, Answer.exercise_id)
                )
            ).tuples()
            for attempt_id, exercise_id in wrong_rows:
                wrong_by_attempt[attempt_id].append(exercise_id)
        sent = publish_outbox_batch(
            rows,
            publish=lambda item: publish(
                item[0].task_id,
                uuid4(),
                attempt_resume_envelope(
                    item[1],
                    item[0].version_id,
                    wrong_question_ids=wrong_by_attempt[item[1].id],
                ),
            ),
            mark_published=lambda item: setattr(item[0], "status", "published"),
        )
        await session.commit()
    return sent


async def dispatch_manual_review_resume_pending(
    publish: Callable[[UUID, UUID, ManualReviewEnvelope], None],
    *,
    batch_size: int = 20,
) -> int:
    """发布持久化人工复核反馈。"""

    async def load(session: AsyncSession) -> list[ManualReviewResumeOutbox]:
        return list(
            await session.scalars(
                select(ManualReviewResumeOutbox)
                .where(ManualReviewResumeOutbox.status == "pending")
                .order_by(ManualReviewResumeOutbox.created_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )

    return await _dispatch_outbox_rows(
        load,
        publish=lambda row: publish(
            row.task_id,
            uuid4(),
            ManualReviewEnvelope(event_id=row.id, feedback=row.feedback),
        ),
        mark_published=lambda row: setattr(row, "status", "published"),
    )


async def dispatch_wrong_book_selection_pending(
    publish: Callable[[UUID, UUID, ResumeEnvelope], None], *, batch_size: int = 20
) -> int:
    """发布错题选择恢复事件。"""

    async def load(session: AsyncSession) -> list[WrongBookSelectionOutbox]:
        return list(
            await session.scalars(
                select(WrongBookSelectionOutbox)
                .where(WrongBookSelectionOutbox.status == "pending")
                .order_by(WrongBookSelectionOutbox.created_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )

    return await _dispatch_outbox_rows(
        load,
        publish=lambda row: publish(
            row.task_id,
            uuid4(),
            wrong_book_selection_resume_envelope(
                event_id=row.id,
                task_id=row.task_id,
                version_id=row.version_id,
                selected_wrong_question_ids=[
                    UUID(item) for item in row.selected_wrong_question_ids
                ],
            ),
        ),
        mark_published=lambda row: setattr(row, "status", "published"),
    )
