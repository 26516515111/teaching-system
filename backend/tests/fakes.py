"""Backend test fakes."""

import hashlib
from collections.abc import Sequence

from teaching_learning.providers.embeddings import EMBEDDING_DIMENSION
from teaching_learning.providers.search import SearchResult


class FakeEmbeddingProvider:
    """Deterministically embed text without network calls."""

    def __init__(
        self, dimension: int = EMBEDDING_DIMENSION, model_key: str = "fake-v1"
    ) -> None:
        self.dimension = dimension
        self.model_key = model_key
        self.calls: list[list[str]] = []
        self.error: Exception | None = None

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.error is not None:
            raise self.error
        vectors: list[list[float]] = []
        for text in texts:
            digest = hashlib.sha256(
                f"{self.model_key}\0{text}".encode("utf-8")
            ).digest()
            vectors.append(
                [
                    (digest[index % len(digest)] / 127.5) - 1.0
                    for index in range(self.dimension)
                ]
            )
        return vectors


class FakeChatProvider:
    """Return queued structured chat responses without network access."""

    def __init__(self, responses: Sequence[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[list[dict[str, str]]] = []

    async def ainvoke(self, messages: Sequence[dict[str, str]]) -> str:
        self.calls.append([dict(message) for message in messages])
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeSearchProvider:
    """Return queued validated search batches without network access."""

    def __init__(self, responses: Sequence[Sequence[SearchResult] | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, int]] = []

    async def ainvoke(self, query: str, *, max_results: int) -> list[SearchResult]:
        self.calls.append((query, max_results))
        response = self.responses.pop(0) if self.responses else []
        if isinstance(response, Exception):
            raise response
        return list(response)
