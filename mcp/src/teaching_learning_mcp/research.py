"""Bounded web-search implementation exposed by research-mcp."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter

from teaching_learning_mcp.models import SearchResult

_MAX_RESPONSE_BYTES = 1024 * 1024
_RESULTS = TypeAdapter(list[SearchResult])
_URL = TypeAdapter(HttpUrl)


class SearchBackend(Protocol):
    async def search(self, query: str, max_results: int) -> list[SearchResult]: ...


class _ProviderItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1, max_length=500)
    url: HttpUrl
    content: str = Field(min_length=1, max_length=20_000)


class _ProviderResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    results: list[_ProviderItem] = Field(max_length=100)


class TavilySearchBackend:
    def __init__(self, *, api_key: str | None, base_url: str, timeout: float) -> None:
        if not api_key:
            raise ValueError("search_api_key_missing")
        parsed = httpx.URL(base_url)
        if (
            parsed.scheme != "https"
            or not parsed.host
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("search_base_url_must_use_https")
        self._api_key = api_key
        self._base_url = str(parsed).rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout)

    async def search(self, query: str, max_results: int) -> list[SearchResult]:
        async with self._client.stream(
            "POST",
            f"{self._base_url}/search",
            json={
                "api_key": self._api_key,
                "query": query,
                "max_results": max_results,
            },
        ) as response:
            if response.status_code == 429:
                raise RuntimeError("search_rate_limited")
            if response.is_error:
                raise RuntimeError(f"search_provider_error:{response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                    raise RuntimeError("search_response_too_large")
                body.extend(chunk)
        parsed = _ProviderResponse.model_validate_json(body)
        accessed_at = datetime.now(UTC).isoformat()
        return [
            SearchResult(
                title=item.title.strip(),
                url=item.url,
                snippet=item.content.strip(),
                accessed_at=accessed_at,
            )
            for item in parsed.results[:max_results]
        ]

    async def aclose(self) -> None:
        await self._client.aclose()


class OfflineSearchBackend:
    """Explicit deterministic backend used only for protocol verification."""

    async def search(self, query: str, max_results: int) -> list[SearchResult]:
        accessed_at = "2000-01-01T00:00:00+00:00"
        return [
            SearchResult(
                title=f"Offline MCP result {index + 1}: {query}",
                url=_URL.validate_python(
                    "https://example.invalid/search"
                    f"?q={quote_plus(query)}&n={index + 1}"
                ),
                snippet=(
                    "Deterministic offline result for MCP protocol verification. "
                    f"Query: {query}"
                ),
                accessed_at=accessed_at,
            )
            for index in range(max_results)
        ]


class ResearchTools:
    def __init__(self, backend: SearchBackend) -> None:
        self._backend = backend

    async def web_search(
        self, query: str, max_results: int = 3
    ) -> list[dict[str, object]]:
        """搜索网页并返回有界的标题、URL、摘要和访问时间。"""

        normalized = " ".join(query.split())
        if not normalized or len(normalized) > 2_000:
            raise ValueError("query_length_must_be_between_1_and_2000")
        if max_results < 1 or max_results > 3:
            raise ValueError("max_results_must_be_between_1_and_3")
        results = await self._backend.search(normalized, max_results)
        validated = _RESULTS.validate_python(results[:max_results])
        return [item.model_dump(mode="json") for item in validated]
