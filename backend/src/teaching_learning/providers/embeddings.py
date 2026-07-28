"""Embedding provider boundary and shared batch validation."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

EMBEDDING_DIMENSION = 4096


class EmbeddingProvider(Protocol):
    """OpenAI-compatible embedding boundary used by ingestion."""

    dimension: int
    model_key: str

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one fixed-width vector per input text."""


class EmbeddingBatchError(ValueError):
    """Raised when provider output violates the embedding batch contract."""


def validate_embedding_batch(
    texts: Sequence[str],
    vectors: Sequence[Sequence[float]],
    *,
    expected_dimension: int,
) -> list[list[float]]:
    """Validate count, width, numeric values, and schema dimension."""

    if expected_dimension != EMBEDDING_DIMENSION:
        raise EmbeddingBatchError("unsupported_embedding_dimension")
    if len(vectors) != len(texts):
        raise EmbeddingBatchError("embedding_count_mismatch")
    normalized: list[list[float]] = []
    for vector in vectors:
        if len(vector) != expected_dimension:
            raise EmbeddingBatchError("inconsistent_batch_dimension")
        values = [float(value) for value in vector]
        if not all(math.isfinite(value) for value in values):
            raise EmbeddingBatchError("non_finite_embedding")
        normalized.append(values)
    return normalized
