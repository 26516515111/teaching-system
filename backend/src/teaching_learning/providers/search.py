"""Async search provider boundary and Tavily HTTP adapter."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, HttpUrl, SecretStr, ValidationError


class SearchResult(BaseModel):
    """Validated provider-neutral search result."""

    title: str
    url: HttpUrl
    snippet: str
    accessed_at: datetime


class SearchProvider(Protocol):
    async def ainvoke(self, query: str, *, max_results: int) -> list[SearchResult]: ...


class SearchConfigurationError(RuntimeError): ...


class SearchResponseError(RuntimeError): ...


class SearchTimeoutError(SearchResponseError): ...


class SearchRateLimitError(SearchResponseError): ...


class _TavilyItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str
    url: HttpUrl
    content: str


class _TavilyResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    results: list[_TavilyItem]


def normalize_url(url: str) -> str:
    """Canonicalize HTTP URLs for stable citation deduplication."""

    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not (
        (parts.scheme.lower() == "https" and port == 443)
        or (parts.scheme.lower() == "http" and port == 80)
    ):
        host = f"{host}:{port}"
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), host, path, parts.query, ""))


class TavilySearchProvider:
    def __init__(
        self,
        *,
        api_key: SecretStr | str | None,
        base_url: str = "https://api.tavily.com",
        timeout_seconds: float = 15.0,
        max_connections: int = 20,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not key:
            raise SearchConfigurationError("search_api_key_missing")
        if timeout_seconds <= 0 or max_connections <= 0:
            raise SearchConfigurationError("invalid_search_http_configuration")
        self._api_key = key
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=max_connections),
        )

    async def ainvoke(self, query: str, *, max_results: int) -> list[SearchResult]:
        if max_results <= 0:
            raise ValueError("invalid_max_results")
        try:
            response = await self._client.post(
                f"{self._base_url}/search",
                json={
                    "api_key": self._api_key,
                    "query": query,
                    "max_results": max_results,
                },
            )
        except httpx.TimeoutException as error:
            raise SearchTimeoutError("search_timeout") from error
        except httpx.HTTPError as error:
            raise SearchResponseError("search_provider_error") from error
        if response.status_code == 429:
            raise SearchRateLimitError("search_rate_limited")
        if response.is_error:
            raise SearchResponseError("search_provider_error")
        try:
            payload = _TavilyResponse.model_validate(response.json())
            now = datetime.now(UTC)
            return [
                SearchResult(
                    title=item.title.strip(),
                    url=normalize_url(str(item.url)),
                    snippet=item.content.strip(),
                    accessed_at=now,
                )
                for item in payload.results
            ]
        except (ValueError, ValidationError) as error:
            raise SearchResponseError("invalid_search_response") from error

    async def aclose(self) -> None:
        await self._client.aclose()
