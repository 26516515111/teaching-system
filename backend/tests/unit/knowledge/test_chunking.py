"""Deterministic, traceable chunking behavior."""

import pytest

from teaching_learning.knowledge.chunking import ChunkingError, chunk_blocks
from teaching_learning.knowledge.parsers import TextBlock


def test_chunking_is_deterministic_and_preserves_location_ranges() -> None:
    blocks = [
        TextBlock(
            text="alpha beta gamma delta",
            location={"page": 1},
            metadata={"kind": "paragraph"},
        ),
        TextBlock(
            text="epsilon zeta eta theta",
            location={"page": 2},
            metadata={"kind": "paragraph"},
        ),
    ]

    first = chunk_blocks(blocks, chunk_size=30, overlap=8)
    second = chunk_blocks(blocks, chunk_size=30, overlap=8)

    assert first == second
    assert [chunk.ordinal for chunk in first] == list(range(len(first)))
    assert all(chunk.text.strip() for chunk in first)
    assert all(len(chunk.content_hash) == 64 for chunk in first)
    assert first[0].source_location["start"] == {"page": 1}
    assert first[0].source_location["end"] == {"page": 2}
    assert first[0].metadata["source_block_count"] == 2


def test_chunk_overlap_repeats_context_without_empty_chunks() -> None:
    blocks = [TextBlock("one two three four five", {"line": 1}, {})]

    chunks = chunk_blocks(blocks, chunk_size=13, overlap=4)

    assert len(chunks) >= 2
    assert chunks[0].text[-4:] == chunks[1].text[:4]
    assert all(chunk.text for chunk in chunks)


def test_chunking_prefers_sentence_boundary_near_target_size() -> None:
    blocks = [
        TextBlock(
            "第一句介绍核心概念。第二句提供完整例子。第三句用于检查切片边界。",
            {"line": 1},
            {"kind": "paragraph"},
        )
    ]

    chunks = chunk_blocks(blocks, chunk_size=22, overlap=3)

    assert len(chunks) >= 2
    assert chunks[0].text.endswith("。")
    assert chunks[0].text[-3:] == chunks[1].text[:3]


@pytest.mark.parametrize(
    ("chunk_size", "overlap"),
    [(0, 0), (-1, 0), (10, -1), (10, 10), (10, 11)],
)
def test_chunking_rejects_invalid_parameters(chunk_size: int, overlap: int) -> None:
    with pytest.raises(ChunkingError, match="^invalid_chunking_parameters$"):
        chunk_blocks([], chunk_size=chunk_size, overlap=overlap)


def test_chunking_ignores_empty_blocks() -> None:
    chunks = chunk_blocks(
        [
            TextBlock("   ", {"line": 1}, {}),
            TextBlock("content", {"line": 2}, {}),
        ],
        chunk_size=20,
        overlap=2,
    )

    assert [chunk.text for chunk in chunks] == ["content"]


def test_chunk_ordinals_remain_contiguous_when_separator_windows_are_skipped() -> None:
    chunks = chunk_blocks(
        [
            TextBlock("a", {"line": 1}, {}),
            TextBlock("b", {"line": 2}, {}),
        ],
        chunk_size=1,
        overlap=0,
    )

    assert [chunk.ordinal for chunk in chunks] == [0, 1]


def test_chunking_stops_at_explicit_chunk_budget() -> None:
    with pytest.raises(ChunkingError, match="^chunk_limit_exceeded$"):
        chunk_blocks(
            [TextBlock("abcdefghijklmnopqrstuvwxyz", {"line": 1}, {})],
            chunk_size=5,
            overlap=1,
            max_chunks=2,
        )
