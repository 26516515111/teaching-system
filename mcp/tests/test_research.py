from __future__ import annotations

from pathlib import Path

import pytest

from teaching_learning_mcp.config import Settings
from teaching_learning_mcp.models import SearchResult
from teaching_learning_mcp.research import OfflineSearchBackend, ResearchTools
from teaching_learning_mcp.server import build_server


class CapturingBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def search(self, query: str, max_results: int) -> list[SearchResult]:
        self.calls.append((query, max_results))
        return [
            SearchResult(
                title="Result",
                url="https://example.com/result",
                snippet="Snippet",
                accessed_at="2026-08-15T00:00:00+00:00",
            )
        ]


def settings(tmp_path: Path, *, fake_search: bool = True) -> Settings:
    return Settings(
        search_api_key=None,
        search_base_url="https://api.tavily.com",
        search_timeout_seconds=15,
        fake_search=fake_search,
        output_dir=tmp_path,
        pdf_font_path=None,
    )


async def test_web_search_normalizes_query_and_returns_json() -> None:
    backend = CapturingBackend()
    tools = ResearchTools(backend)

    result = await tools.web_search("  quadratic   functions  ", max_results=2)

    assert backend.calls == [("quadratic functions", 2)]
    assert result[0]["url"] == "https://example.com/result"


@pytest.mark.parametrize("max_results", [0, 4])
async def test_web_search_rejects_unbounded_result_counts(max_results: int) -> None:
    tools = ResearchTools(OfflineSearchBackend())

    with pytest.raises(ValueError, match="max_results"):
        await tools.web_search("algebra", max_results=max_results)


async def test_research_server_registers_only_search_tool(tmp_path: Path) -> None:
    server = build_server("research", settings(tmp_path))

    registered = await server.list_tools()

    assert [tool.name for tool in registered] == ["web_search"]
