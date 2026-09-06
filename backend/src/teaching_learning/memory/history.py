"""Safe public projection of LangGraph checkpoint history."""

from dataclasses import dataclass
from typing import Any

from langchain_core.runnables.config import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel, ConfigDict

from teaching_learning.shared.logging import redact_sensitive

REVIEW_STATE_FIELDS = frozenset(
    {
        "status",
        "waiting_reason",
        "version_id",
        "approved_version_id",
        "quality_issues",
        "attention_summary",
        "branch_id",
    }
)


class StateChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    before: object | None
    after: object | None


class CheckpointReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checkpoint_id: str | None
    state_changes: list[StateChange]
    messages_added: list[dict[str, object]]
    created_at: str | None = None
    node: str | None = None
    restorable: bool = False
    non_restorable_reason: str | None = None


class ReviewPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CheckpointReviewItem]
    next_before_checkpoint_id: str | None = None


class CheckpointReviewProjector:
    def project(self, previous: Any | None, current: Any) -> CheckpointReviewItem:
        old = getattr(previous, "values", {}) if previous is not None else {}
        new = getattr(current, "values", {})
        changes = [
            StateChange(field=field, before=old.get(field), after=new.get(field))
            for field in sorted(REVIEW_STATE_FIELDS)
            if old.get(field) != new.get(field)
        ]
        old_ids = {
            str(item.get("id"))
            for item in old.get("messages", [])
            if isinstance(item, dict)
        }
        messages = []
        for raw in new.get("messages", []):
            if not isinstance(raw, dict) or str(raw.get("id")) in old_ids:
                continue
            projected = {
                key: raw[key]
                for key in ("id", "role", "content", "created_at", "source_node")
                if key in raw
            }
            safe = redact_sensitive(projected)
            if isinstance(safe, dict):
                messages.append(safe)
        config = getattr(current, "config", {})
        configurable = (
            config.get("configurable", {}) if isinstance(config, dict) else {}
        )
        checkpoint_id = (
            configurable.get("checkpoint_id")
            if isinstance(configurable, dict)
            else None
        )
        return CheckpointReviewItem(
            checkpoint_id=str(checkpoint_id) if checkpoint_id is not None else None,
            state_changes=changes,
            messages_added=messages,
        )


@dataclass(frozen=True)
class Restorability:
    restorable: bool
    reason: str | None = None


def check_public_restorability(snapshot: Any) -> Restorability:
    config = getattr(snapshot, "config", {})
    configurable = config.get("configurable", {}) if isinstance(config, dict) else {}
    if configurable.get("checkpoint_ns") not in {None, ""}:
        return Restorability(False, "checkpoint_not_root")
    metadata = getattr(snapshot, "metadata", {}) or {}
    if not metadata.get("root_superstep_complete", False):
        return Restorability(False, "checkpoint_integrity_unproven")
    if metadata.get("pending_writes") or metadata.get("write_errors"):
        return Restorability(False, "checkpoint_pending_writes")
    if metadata.get("parallel_barrier_open", False):
        return Restorability(False, "checkpoint_parallel_update_incomplete")
    return Restorability(True)


class _TupleSnapshot:
    def __init__(self, item: Any) -> None:
        self.config = item.config
        checkpoint = item.checkpoint
        values = checkpoint.get("channel_values", {})
        self.values = values if isinstance(values, dict) else {}
        self.metadata = dict(item.metadata or {})
        self.metadata["pending_writes"] = list(item.pending_writes or [])
        self.metadata["root_superstep_complete"] = (
            self.metadata.get("source") == "loop"
            and bool(self.values)
            and not item.pending_writes
        )
        self.parent_config = item.parent_config
        self.created_at = checkpoint.get("ts")


class CheckpointHistoryReader:
    def __init__(self, saver: AsyncPostgresSaver) -> None:
        self._saver = saver
        self._projector = CheckpointReviewProjector()

    async def list_history(
        self,
        *,
        thread_id: str,
        limit: int,
        before: str | None,
    ) -> ReviewPage:
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        before_config: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": "",
                    "checkpoint_id": before,
                }
            }
            if before
            else None
        )
        tuples = [
            item
            async for item in self._saver.alist(
                config, before=before_config, limit=limit + 1
            )
        ]
        snapshots = [_TupleSnapshot(item) for item in tuples[:limit]]
        items: list[CheckpointReviewItem] = []
        for index, current in enumerate(snapshots):
            previous = snapshots[index + 1] if index + 1 < len(snapshots) else None
            review = self._projector.project(previous, current)
            restorability = check_public_restorability(current)
            review.created_at = current.created_at
            review.node = str(current.metadata.get("source", "workflow"))
            review.restorable = restorability.restorable
            review.non_restorable_reason = restorability.reason
            items.append(review)
        next_before = items[-1].checkpoint_id if len(tuples) > limit and items else None
        return ReviewPage(items=items, next_before_checkpoint_id=next_before)

    async def check_restorability(
        self, *, thread_id: str, checkpoint_id: str
    ) -> Restorability:
        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
                "checkpoint_id": checkpoint_id,
            }
        }
        tuples = [item async for item in self._saver.alist(config, limit=1)]
        if not tuples:
            return Restorability(False, "checkpoint_not_found")
        return check_public_restorability(_TupleSnapshot(tuples[0]))
