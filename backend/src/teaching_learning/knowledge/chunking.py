"""Deterministic character chunking with source traceability."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from teaching_learning.knowledge.parsers import Location, Metadata, TextBlock


class ChunkingError(ValueError):
    """Raised when chunking parameters are invalid."""


@dataclass(frozen=True)
class ChunkDraft:
    """One stable, not-yet-persisted document chunk."""

    ordinal: int
    text: str
    source_location: dict[str, object]
    metadata: Metadata
    content_hash: str


@dataclass(frozen=True)
class _SourceSpan:
    start: int
    end: int
    location: Location
    metadata: Metadata


def chunk_blocks(
    blocks: list[TextBlock], *, chunk_size: int, overlap: int
) -> list[ChunkDraft]:
    """Create stable character chunks while retaining intersected source blocks."""

    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ChunkingError("invalid_chunking_parameters")
    populated = [block for block in blocks if block.text.strip()]
    if not populated:
        return []

    text_parts: list[str] = []
    spans: list[_SourceSpan] = []
    cursor = 0
    for block in populated:
        text = block.text.strip()
        if text_parts:
            text_parts.append(" ")
            cursor += 1
        start = cursor
        text_parts.append(text)
        cursor += len(text)
        spans.append(_SourceSpan(start, cursor, block.location, block.metadata))
    full_text = "".join(text_parts)

    drafts: list[ChunkDraft] = []
    step = chunk_size - overlap
    for start in range(0, len(full_text), step):
        end = min(start + chunk_size, len(full_text))
        text = full_text[start:end]
        if not text:
            continue
        sources = [span for span in spans if span.start < end and span.end > start]
        if not sources:
            continue
        drafts.append(
            ChunkDraft(
                ordinal=len(drafts),
                text=text,
                source_location={
                    "start": sources[0].location,
                    "end": sources[-1].location,
                    "locations": [source.location for source in sources],
                },
                metadata={
                    "source_block_count": len(sources),
                    "source_metadata": [source.metadata for source in sources],
                },
                content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            )
        )
        if end == len(full_text):
            break
    return drafts
