"""Backend test fakes."""

import hashlib
from collections.abc import Sequence


class FakeEmbeddingProvider:
    """Deterministically embed text without network calls."""

    def __init__(self, dimension: int = 1536) -> None:
        self.dimension = dimension
        self.calls: list[list[str]] = []
        self.error: Exception | None = None

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.error is not None:
            raise self.error
        vectors: list[list[float]] = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vectors.append(
                [
                    (digest[index % len(digest)] / 127.5) - 1.0
                    for index in range(self.dimension)
                ]
            )
        return vectors
