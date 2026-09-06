"""Lifecycle boundary for PostgresStore and PostgresSaver."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from langgraph.store.postgres.base import PostgresIndexConfig

from teaching_learning.config import Settings
from teaching_learning.providers.embeddings import (
    EMBEDDING_DIMENSION,
    EmbeddingProvider,
)
from teaching_learning.providers.runtime import embedding_provider


@dataclass(frozen=True)
class OpenedMemoryBackend:
    store: AsyncPostgresStore
    saver: AsyncPostgresSaver


class MemoryBackend:
    def __init__(
        self, postgres_url: str, *, embedding_provider: EmbeddingProvider
    ) -> None:
        if embedding_provider.dimension != EMBEDDING_DIMENSION:
            raise ValueError("unsupported_embedding_dimension")
        self._postgres_url = postgres_url
        self._embedding_provider = embedding_provider

    @asynccontextmanager
    async def open(self, *, setup: bool = False) -> AsyncIterator[OpenedMemoryBackend]:
        async def embed(texts: Sequence[str]) -> list[list[float]]:
            return await self._embedding_provider.embed(texts)

        index_config: PostgresIndexConfig = {
            "dims": EMBEDDING_DIMENSION,
            "embed": embed,
            "distance_type": "cosine",
            # pgvector exposes hnsw/ivfflat access methods; ``flat`` is a
            # package-level option but is not a PostgreSQL index method.
            "ann_index_config": {"kind": "hnsw"},
        }
        store_manager = AsyncPostgresStore.from_conn_string(
            self._postgres_url,
            index=index_config,
        )
        saver_manager = AsyncPostgresSaver.from_conn_string(self._postgres_url)
        async with store_manager as store, saver_manager as saver:
            if setup:
                await store.setup()
                await saver.setup()
            yield OpenedMemoryBackend(store=store, saver=saver)


def build_memory_backend(settings: Settings) -> MemoryBackend:
    url = str(settings.database_url).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    return MemoryBackend(url, embedding_provider=embedding_provider(settings))
