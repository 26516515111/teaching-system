"""错题本的 PostgreSQL 持久化 adapter。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import Exercise, WrongBookEntry
from teaching_learning.db import get_sessionmaker


class SqlWrongBookStore:
    """幂等保存学生明确选择且属于当前任务的错题。"""

    async def save(
        self, student_id: UUID, task_id: UUID, exercise_ids: list[UUID]
    ) -> list[UUID]:
        # 输入学生、来源任务和选择；输出已保存题目 ID；下一跳完成工作流。
        if not exercise_ids:
            return []
        selected = list(dict.fromkeys(exercise_ids))
        async with self._session() as session:
            valid_ids = list(
                await session.scalars(
                    select(Exercise.id).where(
                        Exercise.task_id == task_id,
                        Exercise.id.in_(selected),
                    )
                )
            )
            if set(valid_ids) != set(selected):
                raise ValueError("invalid_wrong_question_selection")
            await session.execute(
                insert(WrongBookEntry)
                .values(
                    [
                        {
                            "student_id": student_id,
                            "exercise_id": exercise_id,
                            "source_task_id": task_id,
                        }
                        for exercise_id in selected
                    ]
                )
                .on_conflict_do_nothing(
                    index_elements=["student_id", "exercise_id"]
                )
            )
            await session.commit()
        return selected
    def __init__(self, session: AsyncSession | None = None) -> None:
        self._provided_session = session

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[AsyncSession]:
        if self._provided_session is not None:
            yield self._provided_session
            return
        async with get_sessionmaker()() as session:
            yield session
