"""Retention contracts that preserve named checkpoints and active revisions."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import Task
from teaching_learning.memory.models import (
    MemoryWorkOutbox,
    TaskFeedback,
    TaskRollbackRequest,
)
from teaching_learning.memory.namespaces import ALLOWED_TASK_TYPES, MemoryNamespace
from teaching_learning.memory.schemas import Episode, ProfileSuppression
from teaching_learning.memory.scope import MemoryScope


class RetentionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ordinary_checkpoint_days: int = Field(default=90, ge=1)
    suppression_days: int = Field(default=90, ge=1)


class OfflineProfileRebuildCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rebuild_run_id: UUID
    scope: MemoryScope
    reason: Literal[
        "profile_recovery", "algorithm_backfill", "long_term_conflict_analysis"
    ]

    @property
    def staging_prefix(self) -> str:
        return f"rebuild:{self.rebuild_run_id}"


@dataclass(frozen=True)
class ReconciliationIssue:
    kind: Literal[
        "missing_episode",
        "missing_checkpoint",
        "incomplete_profile_manifest",
        "missing_vector",
        "stale_deleted_task_episode",
    ]
    task_id: UUID | None
    reference: str


@dataclass(frozen=True)
class EraseResult:
    user_id: UUID
    completed: bool
    deleted_store_items: int
    deleted_threads: int


@dataclass(frozen=True)
class RetentionResult:
    archived_episodes: int
    deleted_threads: int
    deleted_suppressions: int


class MemoryRetention:
    def __init__(
        self,
        *,
        store: AsyncPostgresStore,
        saver: AsyncPostgresSaver,
        session: AsyncSession,
    ) -> None:
        self._store = store
        self._saver = saver
        self._session = session
        self._namespaces = MemoryNamespace()

    async def erase_user(self, *, scope: MemoryScope) -> EraseResult:
        tasks = list(
            await self._session.scalars(
                select(Task).where(Task.owner_id == scope.user_id)
            )
        )
        namespaces = [self._namespaces.user_profile(scope=scope)]
        for task_type in sorted(ALLOWED_TASK_TYPES):
            namespaces.append(
                self._namespaces.episodes(scope=scope, task_type=task_type)
            )
        namespaces.extend(
            self._namespaces.critiques(scope=scope, task_id=task.id) for task in tasks
        )
        deleted_items = 0
        for namespace in namespaces:
            while True:
                items = await self._store.asearch(
                    namespace, query=None, limit=100, offset=0
                )
                if not items:
                    break
                for item in items:
                    await self._store.adelete(namespace, item.key)
                    deleted_items += 1
                if len(items) < 100:
                    break
        deleted_threads = 0
        for task in tasks:
            if task.thread_id:
                await self._saver.adelete_thread(task.thread_id)
                deleted_threads += 1
        await self._session.execute(
            delete(MemoryWorkOutbox).where(MemoryWorkOutbox.user_id == scope.user_id)
        )
        await self._session.execute(
            delete(TaskFeedback).where(TaskFeedback.actor_id == scope.user_id)
        )
        await self._session.execute(
            delete(TaskRollbackRequest).where(
                TaskRollbackRequest.actor_id == scope.user_id
            )
        )
        await self._session.commit()
        return EraseResult(
            user_id=scope.user_id,
            completed=True,
            deleted_store_items=deleted_items,
            deleted_threads=deleted_threads,
        )

    async def reconcile(self, *, scope: MemoryScope) -> list[ReconciliationIssue]:
        issues: list[ReconciliationIssue] = []
        tasks = list(
            await self._session.scalars(
                select(Task).where(Task.owner_id == scope.user_id)
            )
        )
        for task in tasks:
            if task.thread_id:
                checkpoint = await self._saver.aget_tuple(
                    {"configurable": {"thread_id": task.thread_id}}
                )
                if checkpoint is None and task.status not in {"draft", "queued"}:
                    issues.append(
                        ReconciliationIssue(
                            kind="missing_checkpoint",
                            task_id=task.id,
                            reference=task.thread_id,
                        )
                    )
        return issues

    async def cleanup(
        self,
        *,
        scope: MemoryScope,
        policy: RetentionPolicy | None = None,
        now: datetime | None = None,
    ) -> RetentionResult:
        """Apply only retention actions that are expressible through public APIs."""

        selected = policy or RetentionPolicy()
        current = now or datetime.now(UTC)
        archived = 0
        deleted_suppressions = 0
        deleted_threads = 0
        tasks = list(
            await self._session.scalars(
                select(Task).where(Task.owner_id == scope.user_id)
            )
        )
        deleted_task_ids = {task.id for task in tasks if task.deleted_at is not None}
        for task_type in sorted(ALLOWED_TASK_TYPES):
            namespace = self._namespaces.episodes(scope=scope, task_type=task_type)
            items = await self._store.asearch(
                namespace, query=None, limit=1000, offset=0
            )
            for item in items:
                value = getattr(item, "value", None)
                if not isinstance(value, dict):
                    continue
                episode = Episode.model_validate(value)
                if episode.task_id not in deleted_task_ids or episode.task_archived:
                    continue
                await self._store.aput(
                    namespace,
                    item.key,
                    episode.model_copy(update={"task_archived": True}).model_dump(
                        mode="json"
                    ),
                    index=["intent", "outcome_summary"],
                )
                archived += 1

        profile_namespace = self._namespaces.user_profile(scope=scope)
        profile_items = await self._store.asearch(
            profile_namespace, query=None, limit=1000, offset=0
        )
        for item in profile_items:
            if not item.key.startswith("suppression:"):
                continue
            value = getattr(item, "value", None)
            if not isinstance(value, dict):
                continue
            suppression = ProfileSuppression.model_validate(value)
            expires = suppression.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            if expires <= current:
                await self._store.adelete(profile_namespace, item.key)
                deleted_suppressions += 1

        cutoff = current - timedelta(days=selected.ordinary_checkpoint_days)
        for task in tasks:
            if task.thread_id is None or task.deleted_at is None:
                continue
            snapshots: list[object] = [
                item
                async for item in self._saver.alist(
                    {"configurable": {"thread_id": task.thread_id}}
                )
            ]
            if not snapshots:
                continue
            has_named = any(
                bool((getattr(item, "metadata", {}) or {}).get("named_restore_point"))
                or bool((getattr(item, "metadata", {}) or {}).get("checkpoint_name"))
                for item in snapshots
            )
            timestamps: list[datetime] = []
            for snapshot in snapshots:
                checkpoint: object = getattr(snapshot, "checkpoint", {})
                raw_ts = checkpoint.get("ts") if isinstance(checkpoint, dict) else None
                if isinstance(raw_ts, str):
                    try:
                        parsed = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    timestamps.append(
                        parsed
                        if parsed.tzinfo is not None
                        else parsed.replace(tzinfo=UTC)
                    )
            if timestamps and not has_named and all(ts <= cutoff for ts in timestamps):
                await self._saver.adelete_thread(task.thread_id)
                deleted_threads += 1
        return RetentionResult(
            archived_episodes=archived,
            deleted_threads=deleted_threads,
            deleted_suppressions=deleted_suppressions,
        )
