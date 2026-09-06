"""Dependency-aware Memory outbox selection."""

from collections.abc import Callable

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.memory.models import MemoryWorkOutbox


async def claim_ready_memory_work(
    session: AsyncSession, *, limit: int = 50
) -> list[MemoryWorkOutbox]:
    dependency = aliased(MemoryWorkOutbox)
    statement = (
        select(MemoryWorkOutbox)
        .where(
            MemoryWorkOutbox.status.in_(("pending", "blocked")),
            or_(
                MemoryWorkOutbox.depends_on_id.is_(None),
                and_(
                    exists(
                        select(dependency.id).where(
                            dependency.id == MemoryWorkOutbox.depends_on_id,
                            dependency.status == "completed",
                        )
                    ),
                    MemoryWorkOutbox.status == "blocked",
                ),
            ),
        )
        .order_by(MemoryWorkOutbox.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(await session.scalars(statement))


async def dispatch_memory_work(
    publish: Callable[[object], None], *, limit: int = 50
) -> int:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        rows = await claim_ready_memory_work(session, limit=limit)
        sent = 0
        for row in rows:
            publish(row.id)
            row.status = "published"
            row.published_at = utc_now()
            sent += 1
        await session.commit()
        return sent
