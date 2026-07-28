"""Async search provider boundary and Tavily HTTP adapter."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    ValidationError,
)

from teaching_learning.shared.metrics import record_model_call

_MAX_RESPONSE_BYTES = 1024 * 1024
_MAX_TITLE_LENGTH = 500
_MAX_SNIPPET_LENGTH = 20_000
_MAX_PROVIDER_RESULTS = 100


class SearchResult(BaseModel):
    """Validated provider-neutral search result."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=_MAX_TITLE_LENGTH)
    url: HttpUrl
    snippet: str = Field(min_length=1, max_length=_MAX_SNIPPET_LENGTH)
    accessed_at: datetime


class SearchProvider(Protocol):
    async def ainvoke(self, query: str, *, max_results: int) -> list[SearchResult]: ...


class SearchConfigurationError(RuntimeError): ...


class SearchResponseError(RuntimeError): ...


class SearchTransientError(SearchResponseError): ...


class SearchTimeoutError(SearchTransientError): ...


class SearchRateLimitError(SearchTransientError): ...


class _TavilyItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field(min_length=1, max_length=_MAX_TITLE_LENGTH)
    url: HttpUrl
    content: str = Field(min_length=1, max_length=_MAX_SNIPPET_LENGTH)


class _TavilyResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    results: list[_TavilyItem] = Field(max_length=_MAX_PROVIDER_RESULTS)


def normalize_url(url: str) -> str:
    """Canonicalize HTTP URLs for stable citation deduplication."""

    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    if port and not (
        (parts.scheme.lower() == "https" and port == 443)
        or (parts.scheme.lower() == "http" and port == 80)
    ):
        host = f"{host}:{port}"
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)))
    return urlunsplit((parts.scheme.lower(), host, path, query, ""))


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
        if (
            api_key is None
            or (isinstance(api_key, str) and not api_key)
            or (isinstance(api_key, SecretStr) and not api_key.get_secret_value())
        ):
            raise SearchConfigurationError("search_api_key_missing")
        if timeout_seconds <= 0 or max_connections <= 0:
            raise SearchConfigurationError("invalid_search_http_configuration")
        try:
            parsed_base_url = httpx.URL(base_url)
        except (TypeError, httpx.InvalidURL) as error:
            raise SearchConfigurationError("search_base_url_must_use_https") from error
        if (
            parsed_base_url.scheme != "https"
            or not parsed_base_url.host
            or parsed_base_url.username
            or parsed_base_url.password
            or parsed_base_url.query
            or parsed_base_url.fragment
        ):
            raise SearchConfigurationError("search_base_url_must_use_https")
        self._api_key = (
            api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        )
        self._base_url = str(parsed_base_url).rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=max_connections),
        )

    async def ainvoke(self, query: str, *, max_results: int) -> list[SearchResult]:
        try:
            results = await self._invoke_search(query, max_results=max_results)
        except Exception:
            record_model_call(provider="tavily", operation="search", status="error")
            raise
        record_model_call(provider="tavily", operation="search", status="ok")
        return results

    async def _invoke_search(
        self, query: str, *, max_results: int
    ) -> list[SearchResult]:
        if max_results <= 0 or max_results > 3:
            raise ValueError("invalid_max_results")
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/search",
                json={
                    "api_key": self._api_key.get_secret_value(),
                    "query": query,
                    "max_results": max_results,
                },
            ) as response:
                if response.status_code == 429:
                    raise SearchRateLimitError("search_rate_limited")
                if response.status_code == 408 or response.status_code >= 500:
                    raise SearchTransientError("search_provider_error")
                if response.is_error:
                    raise SearchResponseError("search_provider_error")
                body = await _read_bounded_response(response)
        except httpx.TimeoutException as error:
            raise SearchTimeoutError("search_timeout") from error
        except httpx.HTTPError as error:
            raise SearchTransientError("search_provider_unavailable") from error
        try:
            payload = _TavilyResponse.model_validate_json(body)
            now = datetime.now(UTC)
            return [
                SearchResult(
                    title=item.title.strip(),
                    url=normalize_url(str(item.url)),
                    snippet=item.content.strip(),
                    accessed_at=now,
                )
                for item in payload.results[:max_results]
            ]
        except (ValueError, ValidationError) as error:
            raise SearchResponseError("invalid_search_response") from error

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


async def _read_bounded_response(response: httpx.Response) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > _MAX_RESPONSE_BYTES:
                raise SearchResponseError("search_response_too_large")
        except ValueError:
            pass
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise SearchResponseError("search_response_too_large")
        body.extend(chunk)
    return bytes(body)
