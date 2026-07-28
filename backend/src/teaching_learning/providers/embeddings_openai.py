"""OpenAI-compatible embedding provider with budget, concurrency and circuit breaker."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from teaching_learning.providers.embeddings import (
    EMBEDDING_DIMENSION,
    EmbeddingBatchError,
    EmbeddingProvider,
    validate_embedding_batch,
)
from teaching_learning.shared.metrics import record_model_call

_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_MAX_INPUT_TEXT_LENGTH = 32_000
_DEFAULT_USER_AGENT = "teaching-learning/0.1 (+embeddings)"


class EmbeddingConfigurationError(RuntimeError):
    """Raised when a real adapter is missing required configuration."""


class EmbeddingResponseError(RuntimeError):
    """Raised for provider or response-contract failures."""


class EmbeddingTransientError(EmbeddingResponseError):
    """Raised for provider failures that are safe to retry."""


class EmbeddingTimeoutError(EmbeddingTransientError):
    """Raised when the provider request times out."""


class EmbeddingRateLimitError(EmbeddingTransientError):
    """Raised when the provider rejects request volume."""


class EmbeddingBudgetExceededError(EmbeddingResponseError):
    """Raised when the rolling token budget has been exhausted."""


class EmbeddingCircuitOpenError(EmbeddingResponseError):
    """Raised when the circuit breaker is open and not yet half-open."""


_NON_RETRIABLE_STATUS = {400, 401, 403, 404, 422}


@dataclass
class _BudgetWindow:
    """Rolling token budget enforced before provider dispatch."""

    limit: int
    window_seconds: float
    consumed: list[tuple[float, int]] = field(default_factory=list)

    def consume(self, amount: int, *, now: float) -> None:
        self._trim(now)
        if amount > self.limit:
            raise EmbeddingBudgetExceededError("embedding_budget_request_too_large")
        if sum(used for _, used in self.consumed) + amount > self.limit:
            raise EmbeddingBudgetExceededError("embedding_budget_exhausted")
        self.consumed.append((now, amount))

    def _trim(self, now: float) -> None:
        cutoff = now - self.window_seconds
        self.consumed = [(ts, used) for ts, used in self.consumed if ts > cutoff]


@dataclass
class _CircuitBreaker:
    """Closed/Open/Half-open circuit breaker protecting workers."""

    failure_threshold: int
    recovery_seconds: float
    _failures: int = 0
    _opened_at: float = 0.0
    _state: str = "closed"

    def before_call(self, *, now: float) -> None:
        if self._state == "open":
            if now - self._opened_at >= self.recovery_seconds:
                self._state = "half-open"
                return
            raise EmbeddingCircuitOpenError("embedding_circuit_open")
        if self._state == "half-open":
            return

    def record_success(self) -> None:
        self._failures = 0
        self._state = "closed"

    def record_failure(self, *, now: float) -> None:
        self._failures += 1
        if self._state == "half-open" or self._failures >= self.failure_threshold:
            self._state = "open"
            self._opened_at = now


class _EmbeddingItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    embedding: list[float] = Field(min_length=1)


class _EmbeddingResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    data: list[_EmbeddingItem] = Field(min_length=1)
    usage: dict[str, int] | None = None


def _estimate_tokens(text: str) -> int:
    """Cheap, conservative token estimate used only for budget enforcement."""

    return max(1, int(len(text) / 3.5) + 1)


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """Async OpenAI-compatible embedding adapter with budget + circuit breaker."""

    def __init__(
        self,
        *,
        api_key: SecretStr | str | None,
        base_url: str = "https://api.openai.com/v1",
        model: str,
        dimension: int = EMBEDDING_DIMENSION,
        send_dimensions: bool = False,
        timeout_seconds: float = 30.0,
        max_connections: int = 20,
        max_batch_size: int = 64,
        max_input_chars_per_request: int = 1_000_000,
        budget_tokens: int = 2_000_000,
        budget_window_seconds: float = 3600.0,
        circuit_failure_threshold: int = 5,
        circuit_recovery_seconds: float = 60.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if (
            api_key is None
            or (isinstance(api_key, str) and not api_key)
            or (isinstance(api_key, SecretStr) and not api_key.get_secret_value())
        ):
            raise EmbeddingConfigurationError("embedding_api_key_missing")
        if not model or not model.strip():
            raise EmbeddingConfigurationError("embedding_model_missing")
        if dimension <= 0:
            raise EmbeddingConfigurationError("invalid_embedding_dimension")
        if timeout_seconds <= 0 or max_connections <= 0:
            raise EmbeddingConfigurationError("invalid_embedding_http_configuration")
        if max_batch_size <= 0:
            raise EmbeddingConfigurationError("invalid_embedding_batch_size")
        if max_input_chars_per_request <= 0:
            raise EmbeddingConfigurationError("invalid_embedding_input_limit")
        try:
            parsed_base_url = httpx.URL(base_url)
        except (TypeError, httpx.InvalidURL) as error:
            raise EmbeddingConfigurationError(
                "embedding_base_url_must_use_https"
            ) from error
        if (
            parsed_base_url.scheme not in {"https", "http"}
            or not parsed_base_url.host
            or parsed_base_url.username
            or parsed_base_url.password
            or parsed_base_url.query
            or parsed_base_url.fragment
        ):
            raise EmbeddingConfigurationError("embedding_base_url_must_use_https")
        self._api_key = (
            api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        )
        self._base_url = str(parsed_base_url).rstrip("/")
        self._model = model
        self._dimension = dimension
        self._send_dimensions = send_dimensions
        self._max_batch_size = max_batch_size
        self._max_input_chars_per_request = max_input_chars_per_request
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=max_connections),
            headers={"User-Agent": _DEFAULT_USER_AGENT},
        )
        self._semaphore = asyncio.Semaphore(max_connections)
        self._budget = _BudgetWindow(
            limit=budget_tokens,
            window_seconds=budget_window_seconds,
        )
        self._circuit = _CircuitBreaker(
            failure_threshold=circuit_failure_threshold,
            recovery_seconds=circuit_recovery_seconds,
        )
        self.dimension = dimension
        self.model_key = f"{model}@{dimension}"

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if len(texts) > self._max_batch_size:
            raise EmbeddingBatchError("embedding_batch_too_large")
        for text in texts:
            if not isinstance(text, str):
                raise EmbeddingBatchError("embedding_input_must_be_text")
            if len(text) > _MAX_INPUT_TEXT_LENGTH:
                raise EmbeddingBatchError("embedding_input_text_too_long")
        total_chars = sum(len(text) for text in texts)
        if total_chars > self._max_input_chars_per_request:
            raise EmbeddingBatchError("embedding_request_input_too_large")
        estimated_tokens = sum(_estimate_tokens(text) for text in texts)
        now = time.monotonic()
        try:
            self._budget.consume(estimated_tokens, now=now)
        except EmbeddingBudgetExceededError:
            record_model_call(
                provider="openai-compatible",
                operation="embedding",
                status="budget_exceeded",
            )
            raise
        try:
            self._circuit.before_call(now=now)
        except EmbeddingCircuitOpenError:
            record_model_call(
                provider="openai-compatible",
                operation="embedding",
                status="circuit_open",
            )
            raise
        try:
            async with self._semaphore:
                raw_vectors = await self._invoke_embeddings(list(texts))
            vectors = validate_embedding_batch(
                texts,
                raw_vectors,
                expected_dimension=self._dimension,
            )
        except EmbeddingBatchError:
            self._circuit.record_failure(now=time.monotonic())
            record_model_call(
                provider="openai-compatible",
                operation="embedding",
                status="error",
            )
            raise
        except Exception:
            self._circuit.record_failure(now=time.monotonic())
            record_model_call(
                provider="openai-compatible",
                operation="embedding",
                status="error",
            )
            raise
        self._circuit.record_success()
        record_model_call(
            provider="openai-compatible", operation="embedding", status="ok"
        )
        return vectors

    async def _invoke_embeddings(self, texts: list[str]) -> list[list[float]]:
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/embeddings",
                headers={
                    "Authorization": f"Bearer {self._api_key.get_secret_value()}",
                },
                json={
                    "model": self._model,
                    "input": texts,
                    "encoding_format": "float",
                    **(
                        {"dimensions": self._dimension}
                        if self._send_dimensions
                        else {}
                    ),
                },
            ) as response:
                if response.status_code == 429:
                    raise EmbeddingRateLimitError("embedding_rate_limited")
                if response.status_code == 408 or response.status_code >= 500:
                    raise EmbeddingTransientError("embedding_provider_error")
                if response.status_code in _NON_RETRIABLE_STATUS or (
                    response.is_error and response.status_code < 500
                ):
                    raise EmbeddingResponseError(
                        f"embedding_provider_error:{response.status_code}"
                    )
                if response.is_error:
                    raise EmbeddingTransientError("embedding_provider_error")
                body = await _read_bounded_response(response)
        except httpx.TimeoutException as error:
            raise EmbeddingTimeoutError("embedding_timeout") from error
        except httpx.HTTPError as error:
            raise EmbeddingTransientError("embedding_provider_unavailable") from error
        try:
            payload = _EmbeddingResponse.model_validate_json(body)
            if len(payload.data) != len(texts):
                raise EmbeddingBatchError("embedding_count_mismatch")
            raw_vectors = [list(item.embedding) for item in payload.data]
        except EmbeddingBatchError:
            raise
        except (ValueError, ValidationError) as error:
            raise EmbeddingResponseError("invalid_embedding_response") from error
        return raw_vectors

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


async def _read_bounded_response(response: httpx.Response) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > _MAX_RESPONSE_BYTES:
                raise EmbeddingResponseError("embedding_response_too_large")
        except ValueError:
            pass
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise EmbeddingResponseError("embedding_response_too_large")
        body.extend(chunk)
    return bytes(body)


__all__ = [
    "EmbeddingBudgetExceededError",
    "EmbeddingCircuitOpenError",
    "EmbeddingConfigurationError",
    "EmbeddingRateLimitError",
    "EmbeddingResponseError",
    "EmbeddingTimeoutError",
    "EmbeddingTransientError",
    "OpenAICompatibleEmbeddingProvider",
]
