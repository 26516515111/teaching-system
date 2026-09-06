import os

import pytest

from teaching_learning.memory.backend import MemoryBackend
from tests.fakes import FakeEmbeddingProvider


@pytest.mark.asyncio
async def test_memory_backend_opens_store_and_saver() -> None:
    url = os.environ["DATABASE_URL"].replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    backend = MemoryBackend(url, embedding_provider=FakeEmbeddingProvider())
    async with backend.open(setup=True) as opened:
        assert opened.store is not None
        assert opened.saver is not None
