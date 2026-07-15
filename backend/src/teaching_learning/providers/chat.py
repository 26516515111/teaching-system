"""Async chat provider boundary and OpenAI-compatible HTTP adapter."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError


class ChatProvider(Protocol):
    """Minimal injectable structured-chat boundary."""

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        """Return the assistant message content."""


class ChatConfigurationError(RuntimeError):
    """Raised when a real adapter is missing required configuration."""


class ChatResponseError(RuntimeError):
    """Raised for provider or response-contract failures."""


class ChatTimeoutError(ChatResponseError):
    """Raised when the provider request times out."""


class ChatRateLimitError(ChatResponseError):
    """Raised when the provider rejects request volume."""


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content: str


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
        client: httpx.AsyncClient | None = None,
    ) -> None:
        key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not key:
            raise ChatConfigurationError("chat_api_key_missing")
        if timeout_seconds <= 0 or max_connections <= 0:
            raise ChatConfigurationError("invalid_chat_http_configuration")
        self._api_key = key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=max_connections),
        )

    async def ainvoke(self, messages: Sequence[Mapping[str, str]]) -> str:
        try:
            response = await self._client.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"model": self._model, "messages": list(messages)},
            )
        except httpx.TimeoutException as error:
            raise ChatTimeoutError("chat_timeout") from error
        except httpx.HTTPError as error:
            raise ChatResponseError("chat_provider_error") from error
        if response.status_code == 429:
            raise ChatRateLimitError("chat_rate_limited")
        if response.is_error:
            raise ChatResponseError("chat_provider_error")
        try:
            completion = _Completion.model_validate(response.json())
            content = completion.choices[0].message.content
            if not content.strip():
                raise ValueError
        except (ValueError, IndexError, ValidationError) as error:
            raise ChatResponseError("invalid_chat_response") from error
        return content

    async def aclose(self) -> None:
        """Close the injected or owned client explicitly."""

        await self._client.aclose()
