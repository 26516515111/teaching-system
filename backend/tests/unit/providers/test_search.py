from datetime import UTC

import httpx
import pytest

from teaching_learning.providers.search import (
    SearchConfigurationError,
    SearchRateLimitError,
    SearchResponseError,
    SearchTimeoutError,
    TavilySearchProvider,
)


def provider(handler, *, api_key="test-key"):
    return TavilySearchProvider(
        api_key=api_key,
        base_url="https://search.example.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.asyncio
async def test_tavily_adapter_validates_and_normalizes_results() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = __import__("json").loads(request.content)
        assert body["max_results"] == 2
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": " Source ",
                        "url": "HTTPS://Example.COM:443/path#fragment",
                        "content": " evidence ",
                    }
                ]
            },
        )

    adapter = provider(handler)
    results = await adapter.ainvoke("question", max_results=2)
    assert str(results[0].url) == "https://example.com/path"
    assert results[0].accessed_at.tzinfo is UTC
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, {"results": "bad"}, {"results": [{}]}])
async def test_invalid_search_payload_raises_stable_error(payload: object) -> None:
    adapter = provider(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(SearchResponseError, match="invalid_search_response"):
        await adapter.ainvoke("question", max_results=2)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_search_timeout_and_rate_limit_are_stable() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("detail", request=request)

    adapter = provider(timeout)
    with pytest.raises(SearchTimeoutError, match="search_timeout"):
        await adapter.ainvoke("question", max_results=2)
    await adapter.aclose()

    adapter = provider(lambda request: httpx.Response(429))
    with pytest.raises(SearchRateLimitError, match="search_rate_limited"):
        await adapter.ainvoke("question", max_results=2)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_search_rejects_invalid_result_limit_before_http() -> None:
    adapter = provider(lambda request: pytest.fail("HTTP must not be called"))
    with pytest.raises(ValueError, match="invalid_max_results"):
        await adapter.ainvoke("question", max_results=0)
    await adapter.aclose()


def test_search_adapter_requires_key_only_when_constructed() -> None:
    with pytest.raises(SearchConfigurationError, match="search_api_key_missing"):
        TavilySearchProvider(api_key=None)
