"""Deterministically triggered instance critique persistence."""

from hashlib import sha256
from typing import Protocol

from teaching_learning.memory.namespaces import MemoryNamespace
from teaching_learning.memory.schemas import InstanceCritique
from teaching_learning.memory.scope import MemoryScope

ALLOWED_CRITIQUE_TRIGGERS = frozenset(
    {"quality_check_failed", "needs_attention", "rollback_with_reason"}
)


def critique_key(node_run_id: str, critique_type: str, critic_version: str) -> str:
    digest = sha256(
        f"{node_run_id}:{critique_type}:{critic_version}".encode()
    ).hexdigest()
    return f"critique:{digest}"


class CritiqueStore(Protocol):
    async def aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: dict[str, object],
        index: list[str] | None = None,
    ) -> None: ...


class CritiqueWriter:
    def __init__(
        self, store: CritiqueStore, namespaces: MemoryNamespace | None = None
    ) -> None:
        self._store, self._namespaces = store, namespaces or MemoryNamespace()

    async def write(
        self,
        *,
        trigger: str,
        scope: MemoryScope,
        task_id: object,
        node_run_id: str,
        critique: InstanceCritique,
    ) -> InstanceCritique:
        if trigger not in ALLOWED_CRITIQUE_TRIGGERS:
            raise ValueError("critique_trigger_not_allowed")
        from uuid import UUID

        namespace = self._namespaces.critiques(scope=scope, task_id=UUID(str(task_id)))
        await self._store.aput(
            namespace,
            critique_key(
                node_run_id, critique.critique_type, critique.critic_prompt_version
            ),
            critique.model_dump(mode="json"),
            index=["observation", "recommendation"],
        )
        return critique
