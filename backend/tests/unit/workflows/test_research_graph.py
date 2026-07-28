import json
from datetime import UTC, datetime

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from teaching_learning.providers.search import (
    SearchRateLimitError,
    SearchResponseError,
    SearchResult,
    SearchTimeoutError,
)
from teaching_learning.workflows.common.capabilities.research_graph import (
    build_research_graph,
)
from teaching_learning.workflows.common.capabilities.understanding_graph import (
    build_understanding_graph,
)
from teaching_learning.workflows.common.contracts.schemas import (
    CourseChunk,
    Gap,
    ResearchStatus,
    UserSnapshot,
)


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
    search = FakeSearch([[{"secret": "raw-payload"}]])
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert state["research_status"] == ResearchStatus.UNAVAILABLE
    assert state["web_sources"] == []
    assert "secret" not in str(state)
    assert not any(isinstance(value, Exception) for value in state.values())


@pytest.mark.asyncio
async def test_permanent_search_failure_is_not_retried() -> None:
    search = FakeSearch([SearchResponseError("search_provider_error")])
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert len(search.calls) == 1
    assert state["search_attempts"] == 1
    assert state["research_status"] == ResearchStatus.UNAVAILABLE


@pytest.mark.asyncio
async def test_transient_search_failure_is_retried() -> None:
    search = FakeSearch(
        [SearchTimeoutError("search_timeout"), [result("https://example.test/source")]]
    )
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert len(search.calls) == 2
    assert state["search_attempts"] == 2
    assert state["research_status"] == ResearchStatus.AVAILABLE


@pytest.mark.asyncio
async def test_search_rate_limit_retries_with_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def record_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("asyncio.sleep", record_sleep)
    search = FakeSearch(
        [
            SearchRateLimitError("search_rate_limited"),
            [result("https://example.test/source")],
        ]
    )
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    assert state["research_status"] == ResearchStatus.AVAILABLE
    assert sleeps == [0.25]


@pytest.mark.asyncio
async def test_search_provider_programming_error_propagates() -> None:
    search = FakeSearch([RuntimeError("provider bug")])
    with pytest.raises(RuntimeError, match="provider bug"):
        await build_research_graph(search).ainvoke({"gaps": gaps()})


@pytest.mark.asyncio
async def test_search_provider_contract_type_error_propagates() -> None:
    search = FakeSearch([object()])
    with pytest.raises(TypeError):
        await build_research_graph(search).ainvoke({"gaps": gaps()})


@pytest.mark.asyncio
async def test_long_gap_fields_are_bounded_before_search() -> None:
    long_gap = Gap.model_construct(
        knowledge_point="k" * 250,
        reason="r" * 600,
        requires_current_info=False,
    )
    search = FakeSearch([[result("https://example.test/source")]])
    state = await build_research_graph(search).ainvoke({"gaps": [long_gap]})
    query, _ = search.calls[0]
    assert len(query) <= 500
    assert len(state["search_questions"][0].knowledge_point) <= 200


@pytest.mark.asyncio
async def test_available_state_round_trips_through_langgraph_serializer() -> None:
    search = FakeSearch([[result("https://example.test/source")]])
    state = await build_research_graph(search).ainvoke({"gaps": gaps()})
    serializer = JsonPlusSerializer()
    encoded = serializer.dumps_typed(state)
    restored = serializer.loads_typed(encoded)
    assert restored["web_sources"][0].url == "https://example.test/source"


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
