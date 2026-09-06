"""Async chat provider boundary and OpenAI-compatible HTTP adapter."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from teaching_learning.shared.metrics import record_model_call

_MAX_RESPONSE_BYTES = 1024 * 1024
_MAX_MESSAGE_CONTENT_LENGTH = 200_000
_ROLE_ALIASES = {
    "human": "user",
    "ai": "assistant",
}


class ChatProvider(Protocol):
    """Minimal injectable structured-chat boundary."""

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        """Return the assistant message content."""


class ChatConfigurationError(RuntimeError):
    """Raised when a real adapter is missing required configuration."""


class ChatResponseError(RuntimeError):
    """Raised for provider or response-contract failures."""


class ChatTransientError(ChatResponseError):
    """Raised for provider failures that are safe to retry."""


class ChatTimeoutError(ChatTransientError):
    """Raised when the provider request times out."""


class ChatRateLimitError(ChatTransientError):
    """Raised when the provider rejects request volume."""


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore")
    # OpenAI-compatible providers may return a string or multimodal content
    # parts such as [{"type": "text", "text": "..."}].
    content: object | None = None


class _Choice(BaseModel):
    model_config = ConfigDict(extra="ignore")
    message: _Message


class _Completion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    choices: list[_Choice]


class OpenAICompatibleChatProvider:
    """Small HTTP adapter without a vendor SDK dependency."""

    def __init__(
        self,
        *,
        api_key: SecretStr | str | None,
        base_url: str = "https://api.openai.com/v1",
        model: str,
        timeout_seconds: float = 30.0,
        max_connections: int = 20,
        max_output_tokens: int = 16_384,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if (
            api_key is None
            or (isinstance(api_key, str) and not api_key)
            or (isinstance(api_key, SecretStr) and not api_key.get_secret_value())
        ):
            raise ChatConfigurationError("chat_api_key_missing")
        if timeout_seconds <= 0 or max_connections <= 0 or max_output_tokens <= 0:
            raise ChatConfigurationError("invalid_chat_http_configuration")
        try:
            parsed_base_url = httpx.URL(base_url)
        except (TypeError, httpx.InvalidURL) as error:
            raise ChatConfigurationError("chat_base_url_must_use_https") from error
        if (
            parsed_base_url.scheme != "https"
            or not parsed_base_url.host
            or parsed_base_url.username
            or parsed_base_url.password
            or parsed_base_url.query
            or parsed_base_url.fragment
        ):
            raise ChatConfigurationError("chat_base_url_must_use_https")
        self._api_key = (
            api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        )
        self._model = model
        self._base_url = str(parsed_base_url).rstrip("/")
        self._max_output_tokens = max_output_tokens
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=max_connections),
        )

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        try:
            content = await self._invoke_completion(messages)
        except Exception:
            record_model_call(
                provider="openai-compatible", operation="chat", status="error"
            )
            raise
        record_model_call(provider="openai-compatible", operation="chat", status="ok")
        return content

    async def _invoke_completion(self, messages: Sequence[Mapping[str, str]]) -> str:
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
                json={
                    "model": self._model,
                    "messages": _normalize_messages(messages),
                    "max_tokens": self._max_output_tokens,
                },
            ) as response:
                if response.status_code == 429:
                    raise ChatRateLimitError("chat_rate_limited")
                if response.status_code == 408 or response.status_code >= 500:
                    raise ChatTransientError("chat_provider_error")
                body = await _read_bounded_response(response)
                if response.is_error:
                    detail = _provider_error_detail(body)
                    raise ChatResponseError(
                        f"chat_provider_error:{response.status_code}:{detail}"
                    )
        except httpx.TimeoutException as error:
            raise ChatTimeoutError("chat_timeout") from error
        except httpx.HTTPError as error:
            raise ChatTransientError("chat_provider_unavailable") from error
        try:
            completion = _Completion.model_validate_json(body)
            content = _completion_text(completion)
        except (ValueError, IndexError, ValidationError) as error:
            raise ChatResponseError("invalid_chat_response") from error
        return content

    async def aclose(self) -> None:
        """Close the HTTP client only when this adapter created it."""

        if self._owns_client:
            await self._client.aclose()


async def _read_bounded_response(response: httpx.Response) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > _MAX_RESPONSE_BYTES:
                raise ChatResponseError("chat_response_too_large")
        except ValueError:
            pass
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise ChatResponseError("chat_response_too_large")
        body.extend(chunk)
    return bytes(body)


def _provider_error_detail(body: bytes) -> str:
    """Return a short, non-secret provider diagnostic for logs and task retry UI."""
    try:
        parsed = json.loads(body.decode("utf-8", errors="replace"))
        error = parsed.get("error") if isinstance(parsed, dict) else None
        if isinstance(error, dict):
            value = error.get("message") or error.get("type") or error.get("code")
            if value:
                return str(value)[:300].replace("\n", " ")
        if isinstance(error, str):
            return error[:300].replace("\n", " ")
    except (ValueError, UnicodeDecodeError):
        pass
    return "provider_rejected_request"


def _completion_text(completion: _Completion) -> str:
    """Normalize string and content-part chat responses to assistant text."""
    if not completion.choices:
        raise ValueError("chat_choices_missing")
    raw = completion.choices[0].message.content
    if isinstance(raw, str):
        text = raw
    elif isinstance(raw, list):
        pieces: list[str] = []
        for part in raw:
            if isinstance(part, str):
                pieces.append(part)
            elif isinstance(part, Mapping):
                value = part.get("text")
                if isinstance(value, str):
                    pieces.append(value)
                elif isinstance(value, Mapping) and isinstance(value.get("value"), str):
                    pieces.append(value["value"])
        text = "".join(pieces)
    else:
        raise ValueError("chat_content_missing")
    if not text.strip() or len(text) > _MAX_MESSAGE_CONTENT_LENGTH:
        raise ValueError("chat_content_invalid")
    return text


def _normalize_messages(
    messages: Sequence[Mapping[str, str]],
) -> list[dict[str, str]]:
    """Translate LangChain role names to roles accepted by OpenAI-compatible APIs."""
    normalized: list[dict[str, str]] = []
    for message in messages:
        item = dict(message)
        role = item.get("role")
        if role in _ROLE_ALIASES:
            item["role"] = _ROLE_ALIASES[role]
        normalized.append(item)
    return normalized
