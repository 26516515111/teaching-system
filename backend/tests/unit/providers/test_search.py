from datetime import UTC

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from teaching_learning.config import Settings
from teaching_learning.providers.search import (
    SearchConfigurationError,
    SearchRateLimitError,
    SearchResponseError,
    SearchTimeoutError,
    SearchTransientError,
    TavilySearchProvider,
    normalize_url,
)


class OversizedStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        for _ in range(1025):
            yield b"x" * 1024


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
async def test_tavily_adapter_enforces_max_results_on_returned_results() -> None:
    adapter = provider(
        lambda request: httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": f"Source {index}",
                        "url": f"https://example.test/{index}",
                        "content": "evidence",
                    }
                    for index in range(5)
                ]
            },
        )
    )
    results = await adapter.ainvoke("question", max_results=2)
    assert len(results) == 2
    await adapter.aclose()


@pytest.mark.asyncio
async def test_search_response_body_has_a_hard_limit() -> None:
    adapter = provider(lambda request: httpx.Response(200, stream=OversizedStream()))
    with pytest.raises(SearchResponseError, match="search_response_too_large"):
        await adapter.ainvoke("question", max_results=2)
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [("title", "x" * 501), ("content", "x" * 20_001)],
)
async def test_search_result_fields_have_hard_limits(field: str, value: str) -> None:
    item = {
        "title": "Source",
        "url": "https://example.test/source",
        "content": "evidence",
    }
    item[field] = value
    adapter = provider(lambda request: httpx.Response(200, json={"results": [item]}))
    with pytest.raises(SearchResponseError, match="invalid_search_response"):
        await adapter.ainvoke("question", max_results=2)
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
@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (400, SearchResponseError),
        (401, SearchResponseError),
        (408, SearchTransientError),
        (500, SearchTransientError),
    ],
)
async def test_search_http_statuses_have_exact_error_categories(
    status: int, error_type: type[SearchResponseError]
) -> None:
    adapter = provider(lambda request: httpx.Response(status))

    with pytest.raises(error_type, match="search_provider_error") as raised:
        await adapter.ainvoke("question", max_results=2)

    assert type(raised.value) is error_type
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("max_results", [0, 4])
async def test_search_rejects_invalid_result_limit_before_http(
    max_results: int,
) -> None:
    adapter = provider(lambda request: pytest.fail("HTTP must not be called"))
    with pytest.raises(ValueError, match="invalid_max_results"):
        await adapter.ainvoke("question", max_results=max_results)
    await adapter.aclose()


def test_search_adapter_requires_key_only_when_constructed() -> None:
    with pytest.raises(SearchConfigurationError, match="search_api_key_missing"):
        TavilySearchProvider(api_key=None)


def test_search_adapter_rejects_insecure_base_url() -> None:
    with pytest.raises(
        SearchConfigurationError, match="search_base_url_must_use_https"
    ):
        TavilySearchProvider(api_key="test-key", base_url="http://search.example.test")


def test_search_adapter_keeps_api_key_wrapped() -> None:
    adapter = TavilySearchProvider(
        api_key=SecretStr("credential-secret"),
        base_url="https://search.example.test",
    )
    assert isinstance(adapter._api_key, SecretStr)
    assert "credential-secret" not in repr(vars(adapter))


@pytest.mark.asyncio
async def test_search_adapter_only_closes_owned_client() -> None:
    shared = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: None))
    injected = TavilySearchProvider(
        api_key="test-key",
        base_url="https://search.example.test",
        client=shared,
    )
    await injected.aclose()
    assert shared.is_closed is False
    await shared.aclose()

    owned = TavilySearchProvider(
        api_key="test-key",
        base_url="https://search.example.test",
    )
    owned_client = owned._client
    await owned.aclose()
    assert owned_client.is_closed is True


def test_normalize_url_sorts_query_and_preserves_ipv6_brackets() -> None:
    assert normalize_url("HTTPS://[2001:DB8::1]:443/path?b=2&a=1#part") == (
        "https://[2001:db8::1]/path?a=1&b=2"
    )


def test_settings_reject_search_result_limit_above_graph_limit() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_secret_key="not-a-placeholder",
            database_url="postgresql+psycopg://user:pass@localhost/db",
            redis_url="redis://localhost:6393/0",
            search_max_results=4,
        )
