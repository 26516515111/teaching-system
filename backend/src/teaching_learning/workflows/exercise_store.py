"""题目集版本和学生作答准备的 PostgreSQL adapter。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from typing import AsyncIterator
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentType, ContentVersion
from teaching_learning.assessments.models import Exercise, ExerciseType, Task
from teaching_learning.db import get_sessionmaker
from teaching_learning.identity.models import UserRole
from teaching_learning.workflows.common.contracts.exercises import (
    ExerciseDraft,
    PersistedExerciseSet,
)
from teaching_learning.workflows.content_models import ExerciseSetContent


class SqlExerciseSetStore:
    """把版本分配、题目持久化和作答状态隐藏在一个小接口后。"""

    def __init__(self, session: AsyncSession | None = None) -> None:
        self._provided_session = session

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[AsyncSession]:
        if self._provided_session is not None:
            yield self._provided_session
            return
        async with get_sessionmaker()() as session:
            yield session

    async def persist_generated_set(
        self,
        *,
        task_id: UUID,
        course_id: UUID,
        questions: list[ExerciseDraft],
    ) -> PersistedExerciseSet:
        async with self._session() as session:
            return await self._persist(
                session,
                task_id=task_id,
                course_id=course_id,
                questions=questions,
            )

    async def prepare_homework_attempt(
        self, *, task_id: UUID, homework_id: UUID, course_id: UUID
    ) -> PersistedExerciseSet | None:
        async with self._session() as session:
            source = await session.scalar(
                select(Task).where(
                    Task.id == homework_id,
                    Task.course_id == course_id,
                    Task.owner_role == UserRole.TEACHER,
                    Task.task_type == "teacher_exercise",
                    Task.status == "completed",
                )
            )
            if source is None:
                return None
            snapshot = source.input_snapshot
            if not isinstance(snapshot, dict) or not snapshot.get("published_at"):
                return None
            source_questions = list(
                await session.scalars(
                    select(Exercise)
                    .where(Exercise.task_id == source.id)
                    .order_by(Exercise.created_at, Exercise.id)
                )
            )
            if not source_questions:
                return None
            drafts = [
                self._draft_from_row(question).model_copy(update={"id": None})
                for question in source_questions
            ]
            return await self._persist(
                session,
                task_id=task_id,
                course_id=course_id,
                questions=drafts,
                source_exercise_ids=[question.id for question in source_questions],
            )

    async def _persist(
        self,
        session: AsyncSession,
        *,
        task_id: UUID,
        course_id: UUID,
        questions: list[ExerciseDraft],
        source_exercise_ids: list[UUID] | None = None,
    ) -> PersistedExerciseSet:
        # 输入任务和严格题目草稿；事务内锁任务、创建不可变版本和 Exercise 查询行，
        # 输出持久化 ID；下一跳可以安全发布 answer_required interrupt。
        task = await session.scalar(
            select(Task).where(Task.id == task_id).with_for_update()
        )
        if task is None:
            raise ValueError("task_not_found")
        if task.course_id != course_id:
            raise ValueError("course_task_mismatch")
        existing = await self._existing(session, task)
        if existing is not None:
            return existing
        if not questions:
            raise ValueError("exercise_set_empty")
        if source_exercise_ids is not None and len(source_exercise_ids) != len(
            questions
        ):
            raise ValueError("source_exercise_mapping_mismatch")

        persisted_questions = [
            question.model_copy(update={"id": question.id or uuid4()})
            for question in questions
        ]
        latest = await session.scalar(
            select(func.max(ContentVersion.version_number)).where(
                ContentVersion.task_id == task.id
            )
        )
        version = ContentVersion(
            task_id=task.id,
            version_number=int(latest or 0) + 1,
            content_type=ContentType.EXERCISE_SET,
            content=ExerciseSetContent(
                audience="exercise",
                title="题目集",
                questions=persisted_questions,
            ).model_dump(mode="json"),
        )
        session.add(version)
        await session.flush()
        for question in persisted_questions:
            assert question.id is not None
            session.add(
                Exercise(
                    id=question.id,
                    task_id=task.id,
                    version_id=version.id,
                    exercise_type=ExerciseType(question.exercise_type),
                    prompt=question.prompt,
                    options=question.options,
                    standard_answer=question.standard_answer,
                    rubric=question.rubric,
                    knowledge_point=question.knowledge_point,
                    max_score=question.max_score,
                )
            )
        if source_exercise_ids is not None:
            clone_source_ids: dict[str, str] = {}
            for clone, source_exercise_id in zip(
                persisted_questions, source_exercise_ids, strict=True
            ):
                if clone.id is None:
                    raise RuntimeError("persisted_exercise_id_missing")
                clone_source_ids[str(clone.id)] = str(source_exercise_id)
            task.input_snapshot = {
                **dict(task.input_snapshot or {}),
                "_source_exercise_ids_by_clone": clone_source_ids,
            }
        task.version_id = version.id
        task.status = (
            "waiting_approval"
            if task.owner_role is UserRole.TEACHER
            else "waiting_answer"
        )
        await session.commit()
        return PersistedExerciseSet(
            version_id=version.id,
            questions=persisted_questions,
        )

    async def _existing(
        self, session: AsyncSession, task: Task
    ) -> PersistedExerciseSet | None:
        if task.version_id is None:
            return None
        rows = list(
            await session.scalars(
                select(Exercise)
                .where(
                    Exercise.task_id == task.id,
                    Exercise.version_id == task.version_id,
                )
                .order_by(Exercise.created_at, Exercise.id)
            )
        )
        if not rows:
            return None
        return PersistedExerciseSet(
            version_id=task.version_id,
            questions=[self._draft_from_row(row) for row in rows],
        )

    @staticmethod
    def _draft_from_row(row: Exercise) -> ExerciseDraft:
        return ExerciseDraft(
            id=row.id,
            exercise_type=row.exercise_type.value,
            prompt=row.prompt,
            options=row.options,
            standard_answer=row.standard_answer,
            rubric=row.rubric,
            knowledge_point=row.knowledge_point,
            max_score=Decimal(str(row.max_score)),
        )
