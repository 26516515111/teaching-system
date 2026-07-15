import json
from datetime import UTC, datetime

import pytest

from teaching_learning.providers.search import SearchResult
from teaching_learning.workflows.research_graph import build_research_graph
from teaching_learning.workflows.schemas import (
    CourseChunk,
    Gap,
    ResearchStatus,
    UserSnapshot,
)
from teaching_learning.workflows.understanding_graph import build_understanding_graph


def result(url: str, *, title: str = "Source") -> SearchResult:
    return SearchResult(
        title=title,
        url=url,
        snippet="Evidence",
        accessed_at=datetime.now(UTC),
    )


class FakeSearch:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, int]] = []

    async def ainvoke(self, query: str, *, max_results: int):
        self.calls.append((query, max_results))
        response = self.responses.pop(0) if self.responses else []
        if isinstance(response, Exception):
            raise response
        return response


class FakeChat:
    async def ainvoke(self, messages):
        return json.dumps(
            {
                "outline": {
                    "title": "Current topic",
                    "learning_objectives": ["Use current evidence"],
                    "knowledge_points": [
                        {"name": "Topic", "description": "Core concept"}
                    ],
                },
                "gaps": [],
            }
        )


def gaps(count: int = 1) -> list[Gap]:
    return [
        Gap(
            knowledge_point=f"Point {index}",
            reason="Missing current evidence",
            requires_current_info=True,
        )
        for index in range(count)
    ]


@pytest.mark.asyncio
async def test_research_limits_questions_and_results() -> None:
    search = FakeSearch(
        [[result(f"https://example.test/{i}/{j}") for j in range(9)] for i in range(5)]
    )
    graph = build_research_graph(search, max_questions=5, max_results=3)
    state = await graph.ainvoke({"gaps": gaps(8)})
    assert len(search.calls) == 5
    assert all(max_results == 3 for _, max_results in search.calls)
    assert len(state["search_questions"]) == 5
    assert len(state["web_sources"]) == 15
    assert state["research_status"] == ResearchStatus.AVAILABLE
    assert state["search_attempts"] == 1


@pytest.mark.asyncio
async def test_normalized_urls_are_deduplicated_and_keep_knowledge_point() -> None:
    search = FakeSearch(
        [
            [
                result("HTTPS://Example.COM:443/path#one", title="First"),
                result("https://example.com/path/", title="Duplicate"),
            ]
        ]
    )
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert len(state["web_sources"]) == 1
    source = state["web_sources"][0]
    assert str(source.url) == "https://example.com/path"
    assert source.knowledge_point == "Point 0"
    assert source.accessed_at.tzinfo is UTC


@pytest.mark.asyncio
async def test_empty_search_retries_twice_then_is_unavailable() -> None:
    search = FakeSearch([[], []])
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert len(search.calls) == 2
    assert state["search_attempts"] == 2
    assert state["web_sources"] == []
    assert state["research_status"] == ResearchStatus.UNAVAILABLE


@pytest.mark.asyncio
async def test_second_round_results_set_attempts_two() -> None:
    search = FakeSearch([[], [result("https://example.test/source")]])
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert state["search_attempts"] == 2
    assert state["research_status"] == ResearchStatus.AVAILABLE


@pytest.mark.asyncio
async def test_invalid_provider_payload_is_not_put_in_state() -> None:
    search = FakeSearch([[{"secret": "raw-payload"}], RuntimeError("secret-error")])
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert state["research_status"] == ResearchStatus.UNAVAILABLE
    assert state["web_sources"] == []
    assert "secret" not in str(state)
    assert not any(isinstance(value, Exception) for value in state.values())


@pytest.mark.asyncio
async def test_no_gaps_requires_no_provider_call() -> None:
    search = FakeSearch([])
    state = await build_research_graph(search).ainvoke({"gaps": []})
    assert search.calls == []
    assert state["research_status"] == ResearchStatus.NOT_REQUIRED
    assert state["search_attempts"] == 0


@pytest.mark.asyncio
async def test_current_information_routes_from_s3_to_a_bounded_s5_query() -> None:
    understanding = await build_understanding_graph(FakeChat()).ainvoke(
        {
            "learning_goal": "Compare current renewable energy adoption",
            "user_snapshot": UserSnapshot(
                grade="Grade 10", learning_level="foundation"
            ),
            "course_chunks": [CourseChunk(text="Energy basics")],
            "current_information_required": True,
        }
    )
    search = FakeSearch([[result("https://example.test/current")]])
    researched = await build_research_graph(search).ainvoke(understanding)
    assert search.calls == [
        ("Current information: Compare current renewable energy adoption", 3)
    ]
    assert len(researched["search_questions"]) == 1
    assert researched["web_sources"][0].knowledge_point == "current_information"
    assert researched["research_status"] == ResearchStatus.AVAILABLE


@pytest.mark.asyncio
async def test_current_information_empty_results_retry_twice() -> None:
    search = FakeSearch([[], []])
    state = await build_research_graph(search).ainvoke(
        {
            "gaps": [],
            "learning_goal": "Recent developments",
            "current_information_required": True,
        }
    )
    assert len(search.calls) == 2
    assert state["search_attempts"] == 2
    assert state["research_status"] == ResearchStatus.UNAVAILABLE


def test_invalid_research_limits_are_rejected() -> None:
    with pytest.raises(ValueError, match="invalid_research_limits"):
        build_research_graph(FakeSearch([]), max_questions=0)
    with pytest.raises(ValueError, match="invalid_research_limits"):
        build_research_graph(FakeSearch([]), max_results=4)
