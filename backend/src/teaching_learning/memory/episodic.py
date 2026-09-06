"""PostgresStore-backed Episodic Memory."""

from typing import Any, Protocol

from langgraph.store.base import SearchItem

from teaching_learning.memory.episode_projection import EpisodeFacts, EpisodeProjection
from teaching_learning.memory.namespaces import MemoryNamespace
from teaching_learning.memory.schemas import Episode, EpisodeQuery, RetrievedEpisode
from teaching_learning.memory.scope import MemoryScope


class EpisodeStore(Protocol):
    async def aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: dict[str, object],
        index: list[str] | None = None,
    ) -> None: ...

    async def aget(self, namespace: tuple[str, ...], key: str) -> object | None: ...

    async def asearch(
        self,
        namespace: tuple[str, ...],
        *,
        query: str | None = None,
        filter: dict[str, Any] | None = None,
        limit: int = 10,
        offset: int = 0,
        refresh_ttl: bool | None = None,
    ) -> list[SearchItem]: ...


class EpisodicMemory:
    def __init__(
        self, store: EpisodeStore, namespaces: MemoryNamespace | None = None
    ) -> None:
        self._store = store
        self._namespaces = namespaces or MemoryNamespace()
        self._projection = EpisodeProjection()

    async def project_episode(self, facts: EpisodeFacts) -> Episode:
        episode = self._projection.build(facts)
        namespace = self._namespaces.episodes(
            scope=facts.scope, task_type=episode.task_type
        )
        await self._store.aput(
            namespace,
            f"episode:{episode.episode_id}",
            episode.model_dump(mode="json"),
            index=[
                "intent",
                "constraints[*]",
                "interventions[*].summary",
                "outcome_summary",
            ],
        )
        return episode

    async def search(self, query: EpisodeQuery) -> list[RetrievedEpisode]:
        raw = await self._store.asearch(
            self._namespaces.episodes(scope=query.scope, task_type=query.task_type),
            query=query.text,
            filter={"episode_status": "ready", "task_archived": False},
            limit=min(query.limit * 4, 40),
        )
        candidates: list[RetrievedEpisode] = []
        for item in raw:
            value = getattr(item, "value", None)
            score = getattr(item, "score", None)
            if not isinstance(value, dict):
                continue
            episode = Episode.model_validate(value)
            relevance = float(score) if isinstance(score, (int, float)) else 0.0
            if (
                episode.episode_status != "ready"
                or episode.task_archived
                or relevance < query.relevance_threshold
            ):
                continue
            recency = 1.0
            final_score = 0.5 * relevance + 0.3 * recency + 0.2 * episode.salience
            candidates.append(
                RetrievedEpisode(
                    episode_id=episode.episode_id,
                    scope=query.scope,
                    task_type=episode.task_type,
                    summary=episode.outcome_summary,
                    episode_status="ready",
                    relevance=relevance,
                    recency=recency,
                    salience=episode.salience,
                    final_score=min(1.0, final_score),
                )
            )
        return sorted(candidates, key=lambda item: item.final_score, reverse=True)[
            : query.limit
        ]

    async def get_episode(
        self,
        *,
        scope: MemoryScope,
        task_type: str,
        episode_id: object,
    ) -> Episode | None:
        item = await self._store.aget(
            self._namespaces.episodes(scope=scope, task_type=task_type),
            f"episode:{episode_id}",
        )
        value = getattr(item, "value", None)
        return Episode.model_validate(value) if isinstance(value, dict) else None
