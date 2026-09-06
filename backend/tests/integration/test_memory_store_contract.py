import os
from uuid import uuid4

import pytest
from langgraph.store.postgres.aio import AsyncPostgresStore

from tests.fakes import FakeEmbeddingProvider


def _postgres_url() -> str:
    return os.environ["DATABASE_URL"].replace(
        "postgresql+psycopg://", "postgresql://", 1
    )


@pytest.mark.asyncio
async def test_postgres_store_supports_4096_dimension_flat_search() -> None:
    embeddings = FakeEmbeddingProvider()

    async def embed(texts: list[str]) -> list[list[float]]:
        return await embeddings.embed(texts)

    manager = AsyncPostgresStore.from_conn_string(
        _postgres_url(),
        index={
            "dims": 4096,
            "embed": embed,
            "distance_type": "cosine",
            "ann_index_config": {"kind": "flat"},
        },
    )
    async with manager as store:
        await store.setup()
        namespace = ("memory", "episodic", "episodes", "contract", uuid4().hex)
        await store.aput(
            namespace,
            "episode:1",
            {"intent": "简洁教案", "summary": "用户偏好简洁输出"},
            index=["intent", "summary"],
        )
        result = await store.asearch(namespace, query="简短教案", limit=3)
        assert [item.key for item in result] == ["episode:1"]
        await store.adelete(namespace, "episode:1")
        assert await store.aget(namespace, "episode:1") is None
