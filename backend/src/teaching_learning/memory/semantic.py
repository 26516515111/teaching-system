"""Versioned Semantic Memory reads and atomic manifest switching."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta
from typing import Any, Protocol

from langgraph.store.base import PutOp

from teaching_learning.db import utc_now
from teaching_learning.memory.namespaces import MemoryNamespace
from teaching_learning.memory.schemas import (
    ProfileLabel,
    ProfileManifest,
    ProfileSuppression,
    SemanticSnapshot,
    UserProfileView,
)
from teaching_learning.memory.scope import MemoryScope
from teaching_learning.memory.semantic_registry import SEMANTIC_REGISTRY


class StoreItem(Protocol):
    value: dict[str, object]


class AsyncStore(Protocol):
    async def aget(self, namespace: tuple[str, ...], key: str) -> StoreItem | None: ...

    async def abatch(self, ops: Iterable[PutOp]) -> list[Any]: ...


class SemanticMemory:
    def __init__(
        self, store: AsyncStore, namespaces: MemoryNamespace | None = None
    ) -> None:
        self._store = store
        self._namespaces = namespaces or MemoryNamespace()

    async def load_task_snapshot(
        self, *, scope: MemoryScope, task_type: str
    ) -> SemanticSnapshot:
        namespace = self._namespaces.user_profile(scope=scope)
        manifest_item = await self._store.aget(namespace, "manifest")
        if manifest_item is None:
            return SemanticSnapshot.empty()
        manifest = ProfileManifest.model_validate(manifest_item.value)
        labels: list[ProfileLabel] = []
        for semantic_key in manifest.active_semantic_keys:
            item = await self._store.aget(
                namespace,
                f"version:{manifest.active_revision}:label:{semantic_key}",
            )
            if item is None:
                raise RuntimeError("profile_manifest_incomplete")
            label = ProfileLabel.model_validate(item.value)
            definition = SEMANTIC_REGISTRY.get(label.semantic_key)
            if (
                definition is not None
                and task_type in definition.scopes
                and label.status == "active"
            ):
                labels.append(label)
        return SemanticSnapshot.build(manifest.active_revision, labels)

    async def list_profile(self, *, scope: MemoryScope) -> UserProfileView:
        namespace = self._namespaces.user_profile(scope=scope)
        item = await self._store.aget(namespace, "manifest")
        if item is None:
            return UserProfileView.empty()
        manifest = ProfileManifest.model_validate(item.value)
        labels = await self._read_revision(namespace, manifest)
        return UserProfileView(
            revision=manifest.active_revision,
            labels=labels,
            content_hash=manifest.content_hash,
        )

    async def apply_user_edit(
        self,
        *,
        scope: MemoryScope,
        semantic_key: str,
        value: str,
        enabled: bool,
        pinned: bool,
    ) -> ProfileLabel:
        definition = SEMANTIC_REGISTRY.get(semantic_key)
        if definition is None or value not in definition.values:
            raise ValueError("invalid_semantic_key_or_value")
        current = await self.list_profile(scope=scope)
        revision = current.revision + 1
        previous = next(
            (item for item in current.labels if item.semantic_key == semantic_key),
            None,
        )
        label = ProfileLabel(
            semantic_key=semantic_key,
            value=value,
            scope=previous.scope
            if previous is not None
            else sorted(definition.scopes)[0],
            origin="user_explicit",
            status="active" if enabled else "disabled",
            pinned=pinned,
            profile_revision=revision,
            preference_weight=previous.preference_weight if previous else 1.0,
            confidence=1.0,
            support_count=previous.support_count if previous else 1,
            contradiction_count=previous.contradiction_count if previous else 0,
            last_confirmed_at=utc_now(),
            source_episode_refs=previous.source_episode_refs if previous else [],
        )
        labels = [item for item in current.labels if item.semantic_key != semantic_key]
        labels.append(label)
        await self._write_revision(scope=scope, revision=revision, labels=labels)
        return label

    async def delete_user_label(self, *, scope: MemoryScope, semantic_key: str) -> None:
        if semantic_key not in SEMANTIC_REGISTRY:
            raise ValueError("invalid_semantic_key")
        current = await self.list_profile(scope=scope)
        revision = current.revision + 1
        remaining = [
            item for item in current.labels if item.semantic_key != semantic_key
        ]
        namespace = self._namespaces.user_profile(scope=scope)
        suppression = ProfileSuppression(
            semantic_key=semantic_key,
            reason="user_deleted",
            expires_at=utc_now() + timedelta(days=90),
        )
        await self._write_revision(
            scope=scope,
            revision=revision,
            labels=remaining,
            extra_ops=[
                PutOp(
                    namespace,
                    f"suppression:{semantic_key}",
                    suppression.model_dump(mode="json"),
                    index=False,
                )
            ],
        )

    async def apply_consolidated_labels(
        self,
        *,
        scope: MemoryScope,
        labels: list[ProfileLabel],
    ) -> UserProfileView:
        current = await self.list_profile(scope=scope)
        namespace = self._namespaces.user_profile(scope=scope)
        eligible: list[ProfileLabel] = []
        for label in labels:
            suppression = await self._store.aget(
                namespace, f"suppression:{label.semantic_key}"
            )
            if suppression is not None:
                try:
                    expires_at = ProfileSuppression.model_validate(
                        suppression.value
                    ).expires_at
                    if expires_at.tzinfo is None:
                        expires_at = expires_at.replace(tzinfo=utc_now().tzinfo)
                    if expires_at > utc_now():
                        continue
                except (AttributeError, ValueError):
                    continue
            eligible.append(label)
        revision = current.revision + 1
        await self._write_revision(
            scope=scope,
            revision=revision,
            labels=eligible,
        )
        manifest = ProfileManifest.from_labels(revision, eligible)
        return UserProfileView(
            revision=revision,
            labels=[
                item.model_copy(update={"profile_revision": revision})
                for item in eligible
            ],
            content_hash=manifest.content_hash,
        )

    async def _read_revision(
        self, namespace: tuple[str, ...], manifest: ProfileManifest
    ) -> list[ProfileLabel]:
        labels: list[ProfileLabel] = []
        for semantic_key in manifest.active_semantic_keys:
            item = await self._store.aget(
                namespace,
                f"version:{manifest.active_revision}:label:{semantic_key}",
            )
            if item is None:
                raise RuntimeError("profile_manifest_incomplete")
            labels.append(ProfileLabel.model_validate(item.value))
        return labels

    async def _write_revision(
        self,
        *,
        scope: MemoryScope,
        revision: int,
        labels: list[ProfileLabel],
        extra_ops: list[PutOp] | None = None,
    ) -> None:
        namespace = self._namespaces.user_profile(scope=scope)
        revised = [
            item.model_copy(update={"profile_revision": revision}) for item in labels
        ]
        manifest = ProfileManifest.from_labels(revision, revised)
        ops = [
            PutOp(
                namespace,
                f"version:{revision}:label:{item.semantic_key}",
                item.model_dump(mode="json"),
                index=False,
            )
            for item in revised
        ]
        ops.extend(extra_ops or [])
        ops.append(
            PutOp(
                namespace,
                "manifest",
                manifest.model_dump(mode="json"),
                index=False,
            )
        )
        await self._store.abatch(ops)
