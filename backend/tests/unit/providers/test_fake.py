from pathlib import Path

import pytest

from teaching_learning.providers.fake import (
    FakeChatProvider,
    FakeEmbeddingProvider,
    FakeObjectStorage,
    FakeSearchProvider,
)


@pytest.mark.asyncio
async def test_fake_providers_are_deterministic_and_match_boundaries(
    tmp_path: Path,
) -> None:
    chat = FakeChatProvider()
    prompt = [{"role": "user", "content": "Explain photosynthesis"}]
    assert await chat.ainvoke(prompt) == await chat.ainvoke(prompt)

    embeddings = FakeEmbeddingProvider()
    vectors = await embeddings.embed(["alpha", "beta"])
    assert len(vectors) == 2
    assert all(len(vector) == embeddings.dimension for vector in vectors)
    assert vectors == await embeddings.embed(["alpha", "beta"])
    assert vectors[0] != vectors[1]

    search = FakeSearchProvider()
    results = await search.ainvoke("current algebra examples", max_results=2)
    assert len(results) == 2
    assert all(
        str(result.url).startswith("https://example.invalid/") for result in results
    )

    storage = FakeObjectStorage(tmp_path)
    key = storage.put_bytes("lesson.md", b"lesson")
    assert storage.exists(key)
    assert storage.get_bytes(key) == b"lesson"
