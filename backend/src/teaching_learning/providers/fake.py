"""Deterministic, offline provider adapters for the local MVP runtime."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from teaching_learning.providers.embeddings import EMBEDDING_DIMENSION
from teaching_learning.providers.search import SearchResult
from teaching_learning.providers.storage import LocalObjectStorage


class FakeChatProvider:
    """Return a stable structured response without making network calls."""

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        canonical = json.dumps(
            [dict(message) for message in messages],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        prompt = next(
            (
                message.get("content", "").strip()
                for message in reversed(messages)
                if message.get("role") == "user"
            ),
            "local lesson",
        )
        if '"response_schema": "lesson_plan_suggestion"' in prompt:
            try:
                request = json.loads(prompt)
                course = request.get("course", {})
                draft = request.get("current_draft", {})
                materials = request.get("selected_materials", [])
                course_name = str(course.get("name", "课程"))
                topic = str(draft.get("topic", "")).strip() or f"{course_name}核心内容"
                reference = str(draft.get("reference_content", "")).strip()
                if not reference and materials:
                    reference = str(materials[0].get("content", ""))[:500]
                reference = reference or f"围绕{topic}设计教学目标、活动与课堂评价。"
                return json.dumps(
                    {"topic": topic, "reference_content": reference},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            except (AttributeError, TypeError, ValueError):
                pass
        return json.dumps(
            {
                "title": "Offline teaching plan",
                "summary": prompt[:200] or "local lesson",
                "sections": [
                    {
                        "heading": "Core concept",
                        "body": f"Deterministic local explanation ({digest}).",
                    }
                ],
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )


class FakeEmbeddingProvider:
    """Generate fixed-width, deterministic vectors from SHA-256 blocks."""

    dimension = EMBEDDING_DIMENSION
    model_key = "fake-sha256-v1"

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    @classmethod
    def _vector(cls, text: str) -> list[float]:
        seed = hashlib.sha256(text.encode("utf-8")).digest()
        values: list[float] = []
        counter = 0
        while len(values) < cls.dimension:
            block = hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
            values.extend((byte - 127.5) / 127.5 for byte in block)
            counter += 1
        return values[: cls.dimension]


class FakeSearchProvider:
    """Return stable example.invalid citations for offline research."""

    async def ainvoke(self, query: str, *, max_results: int) -> list[SearchResult]:
        count = max(0, min(max_results, 3))
        slug = quote(query.strip() or "local", safe="")
        accessed_at = datetime(2026, 1, 1, tzinfo=UTC)
        return [
            SearchResult(
                title=f"Offline source {index + 1}: {query.strip() or 'local'}",
                url=f"https://example.invalid/{slug}/{index + 1}",
                snippet="Deterministic offline search evidence for MVP validation.",
                accessed_at=accessed_at,
            )
            for index in range(count)
        ]


class FakeObjectStorage(LocalObjectStorage):
    """Filesystem object storage explicitly named for fake runtime wiring."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
