"""Integration tests for production embedding and object storage providers.

The S3 storage path is exercised against an in-memory mock (``moto``) by
default and against a live MinIO endpoint when ``S3_LIVE_ENDPOINT`` is set.
The embedding provider path is exercised against an in-process ``httpx``
mock transport by default and against the real OpenAI-compatible endpoint
when ``EMBEDDING_LIVE_API_KEY`` is set. Live runs are gated to keep cost
predictable.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Iterator, Sequence
from typing import Any

import httpx
import pytest

from teaching_learning.providers.embeddings import (
    EMBEDDING_DIMENSION,
    EmbeddingBatchError,
)
from teaching_learning.providers.embeddings_openai import (
    EmbeddingBudgetExceededError,
    EmbeddingCircuitOpenError,
    EmbeddingConfigurationError,
    EmbeddingRateLimitError,
    EmbeddingResponseError,
    EmbeddingTimeoutError,
    EmbeddingTransientError,
    OpenAICompatibleEmbeddingProvider,
)
from teaching_learning.providers.storage import UnsafeObjectKeyError
from teaching_learning.providers.storage_s3 import (
    S3ConfigurationError,
    S3ObjectStorage,
)

_DIMENSION = EMBEDDING_DIMENSION
_BUCKET = "teaching-learning-integration"


# --------------------------------------------------------------------------- #
# S3 storage integration: moto-backed by default, optional live MinIO.        #
# --------------------------------------------------------------------------- #


def _build_live_s3_client() -> Any:
    import boto3  # type: ignore[import-not-found]
    from botocore.config import Config  # type: ignore[import-not-found]

    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_LIVE_ENDPOINT"],
        aws_access_key_id=os.environ.get(
            "STORAGE_S3_ACCESS_KEY_ID", "minio-access-key"
        ),
        aws_secret_access_key=os.environ.get(
            "STORAGE_S3_SECRET_ACCESS_KEY", "minio-secret-key-change-me"
        ),
        region_name=os.environ.get("STORAGE_S3_REGION", "us-east-1"),
        config=Config(s3={"addressing_style": "path"}),
    )


@pytest.fixture
def s3_storage() -> Iterator[S3ObjectStorage]:
    live_endpoint = os.environ.get("S3_LIVE_ENDPOINT")
    if live_endpoint:
        client = _build_live_s3_client()
        try:
            client.head_bucket(Bucket=_BUCKET)
        except Exception:  # noqa: BLE001 - create if missing
            client.create_bucket(Bucket=_BUCKET)
        storage = S3ObjectStorage(
            endpoint_url=live_endpoint,
            bucket=_BUCKET,
            access_key_id=os.environ.get(
                "STORAGE_S3_ACCESS_KEY_ID", "minio-access-key"
            ),
            secret_access_key=os.environ.get(
                "STORAGE_S3_SECRET_ACCESS_KEY", "minio-secret-key-change-me"
            ),
            region=os.environ.get("STORAGE_S3_REGION", "us-east-1"),
            use_tls=False,
            use_path_style=True,
            client=client,
        )
        yield storage
        return
    moto = pytest.importorskip("moto")
    with moto.mock_aws():
        # moto only intercepts boto3 calls when no custom endpoint_url is
        # supplied; passing None makes boto3 use the default AWS endpoint
        # which moto then intercepts.
        storage = S3ObjectStorage(
            endpoint_url=None,
            bucket=_BUCKET,
            access_key_id="test-access-key",
            secret_access_key="test-secret-key",
            region="us-east-1",
            use_tls=False,
            use_path_style=False,
        )
        storage.ensure_bucket()
        yield storage


def test_s3_storage_put_get_exists_and_delete_round_trip(
    s3_storage: S3ObjectStorage,
) -> None:
    payload = b"S3 round-trip integration content"
    key = s3_storage.put_bytes("lecture.pdf", payload)

    assert key.startswith("objects/")
    assert s3_storage.exists(key)
    assert s3_storage.get_bytes(key) == payload

    s3_storage.delete(key)
    assert not s3_storage.exists(key)


def test_s3_storage_delete_missing_key_is_idempotent(
    s3_storage: S3ObjectStorage,
) -> None:
    key = "objects/ab/" + ("a" * 64) + ".txt"
    assert s3_storage.exists(key) is False
    s3_storage.delete(key)  # must not raise
    assert s3_storage.exists(key) is False


def test_s3_storage_restore_bytes_recovers_after_delete(
    s3_storage: S3ObjectStorage,
) -> None:
    payload = b"recoverable lecture content"
    key = s3_storage.put_bytes("notes.docx", payload)
    s3_storage.delete(key)
    assert not s3_storage.exists(key)

    s3_storage.restore_bytes(key, payload)
    assert s3_storage.exists(key)
    assert s3_storage.get_bytes(key) == payload


def test_s3_storage_survives_instance_replacement_for_same_key(
    s3_storage: S3ObjectStorage,
) -> None:
    payload = b"cross-instance durable bytes"
    key = s3_storage.put_bytes("durable.txt", payload)

    live_endpoint = os.environ.get("S3_LIVE_ENDPOINT")
    if live_endpoint:
        access_key = os.environ.get("STORAGE_S3_ACCESS_KEY_ID", "minio-access-key")
        secret_key = os.environ.get(
            "STORAGE_S3_SECRET_ACCESS_KEY", "minio-secret-key-change-me"
        )
        endpoint = live_endpoint
        region = os.environ.get("STORAGE_S3_REGION", "us-east-1")
    else:
        access_key = "test-access-key"
        secret_key = "test-secret-key"
        endpoint = None  # moto intercepts when no endpoint_url is supplied
        region = "us-east-1"
    replacement = S3ObjectStorage(
        endpoint_url=endpoint,
        bucket=_BUCKET,
        access_key_id=access_key,
        secret_access_key=secret_key,
        region=region,
        use_tls=False,
        use_path_style=bool(live_endpoint),
    )
    assert replacement.exists(key)
    assert replacement.get_bytes(key) == payload


def test_s3_storage_rejects_unsafe_keys(s3_storage: S3ObjectStorage) -> None:
    with pytest.raises(UnsafeObjectKeyError):
        s3_storage.get_bytes("../etc/passwd")
    with pytest.raises(UnsafeObjectKeyError):
        s3_storage.get_bytes("objects/../escape")
    with pytest.raises(UnsafeObjectKeyError):
        s3_storage.get_bytes("non_objects_prefix/file.txt")


def test_s3_storage_restore_bytes_rejects_content_mismatch(
    s3_storage: S3ObjectStorage,
) -> None:
    other_payload = b"unrelated bytes"
    digest = "a" * 64
    with pytest.raises(UnsafeObjectKeyError):
        s3_storage.restore_bytes(f"objects/aa/{digest}.txt", other_payload)


def test_s3_storage_configuration_validates_inputs() -> None:
    with pytest.raises(S3ConfigurationError):
        S3ObjectStorage(
            endpoint_url=None,
            bucket="",
            access_key_id="id",
            secret_access_key="secret",
        )
    with pytest.raises(S3ConfigurationError):
        S3ObjectStorage(
            endpoint_url=None,
            bucket="bucket",
            access_key_id="",
            secret_access_key="secret",
        )
    with pytest.raises(S3ConfigurationError):
        S3ObjectStorage(
            endpoint_url="ftp://localhost",
            bucket="bucket",
            access_key_id="id",
            secret_access_key="secret",
            use_tls=True,
        )
    with pytest.raises(S3ConfigurationError):
        S3ObjectStorage(
            endpoint_url="https://localhost",
            bucket="bucket",
            access_key_id="id",
            secret_access_key="secret",
            connect_timeout_seconds=0,
            read_timeout_seconds=1,
        )


# --------------------------------------------------------------------------- #
# OpenAI-compatible embedding provider integration.                          #
# --------------------------------------------------------------------------- #


def _embeddings_payload(
    texts: Sequence[str], dimension: int = _DIMENSION
) -> dict[str, Any]:
    return {
        "data": [
            {"embedding": [float(i) for i in range(dimension)], "index": index}
            for index, _ in enumerate(texts)
        ],
        "model": "text-embedding-3-small",
        "usage": {"prompt_tokens": 10, "total_tokens": 10},
    }


def _embeddings_handler(
    *,
    status: int = 200,
    body: bytes | None = None,
    delay: float | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if delay is not None:
            time.sleep(delay)
        if status >= 400:
            return httpx.Response(status, json={"error": "boom"})
        payload = json.loads(request.content.decode("utf-8"))
        texts = payload["input"]
        return httpx.Response(
            200,
            content=json.dumps(_embeddings_payload(texts, payload.get("dimensions"))),
            headers={"content-type": "application/json"},
        )

    return httpx.MockTransport(handler)


def _provider(
    *,
    transport: httpx.MockTransport | None = None,
    dimension: int = _DIMENSION,
    send_dimensions: bool = True,
    budget_tokens: int = 2_000_000,
    budget_window_seconds: float = 3600.0,
    circuit_failure_threshold: int = 5,
    circuit_recovery_seconds: float = 60.0,
    max_batch_size: int = 64,
    timeout_seconds: float = 30.0,
    api_key: str | None = "test-api-key",
    base_url: str = "https://api.openai.com/v1",
) -> OpenAICompatibleEmbeddingProvider:
    client = httpx.AsyncClient(transport=transport or _embeddings_handler())
    return OpenAICompatibleEmbeddingProvider(
        api_key=api_key,
        base_url=base_url,
        model="text-embedding-3-small",
        dimension=dimension,
        send_dimensions=send_dimensions,
        timeout_seconds=timeout_seconds,
        max_connections=4,
        max_batch_size=max_batch_size,
        budget_tokens=budget_tokens,
        budget_window_seconds=budget_window_seconds,
        circuit_failure_threshold=circuit_failure_threshold,
        circuit_recovery_seconds=circuit_recovery_seconds,
        client=client,
    )


@pytest.mark.asyncio
async def test_embedding_provider_returns_validated_vectors() -> None:
    provider = _provider()
    try:
        vectors = await provider.embed(["hello world", "second chunk"])
    finally:
        await provider.aclose()
    assert len(vectors) == 2
    assert all(len(vector) == _DIMENSION for vector in vectors)


@pytest.mark.asyncio
async def test_embedding_provider_can_omit_optional_dimensions_field() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert "dimensions" not in payload
        assert payload["encoding_format"] == "float"
        return httpx.Response(200, json=_embeddings_payload(payload["input"]))

    provider = _provider(transport=httpx.MockTransport(handler), send_dimensions=False)
    try:
        vectors = await provider.embed(["fixed-width embedding model"])
    finally:
        await provider.aclose()

    assert len(vectors[0]) == _DIMENSION


@pytest.mark.asyncio
async def test_embedding_provider_empty_input_returns_empty() -> None:
    provider = _provider()
    try:
        assert await provider.embed([]) == []
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_rate_limit_is_transient() -> None:
    provider = _provider(transport=_embeddings_handler(status=429))
    with pytest.raises(EmbeddingRateLimitError):
        await provider.embed(["rate-limited"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_server_error_is_transient() -> None:
    provider = _provider(transport=_embeddings_handler(status=503))
    with pytest.raises(EmbeddingTransientError):
        await provider.embed(["service-unavailable"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_auth_error_is_not_transient() -> None:
    provider = _provider(transport=_embeddings_handler(status=401))
    with pytest.raises(EmbeddingResponseError):
        await provider.embed(["unauthorized"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_validation_error_is_not_transient() -> None:
    provider = _provider(transport=_embeddings_handler(status=422))
    with pytest.raises(EmbeddingResponseError):
        await provider.embed(["bad-request"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_timeout_is_separate_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated read timeout", request=request)

    provider = _provider(transport=httpx.MockTransport(handler))
    with pytest.raises(EmbeddingTimeoutError):
        await provider.embed(["slow"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_dimension_mismatch_raises_batch_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [{"embedding": [0.1, 0.2, 0.3], "index": 0}],
                "model": "text-embedding-3-small",
            },
        )

    provider = _provider(transport=httpx.MockTransport(handler))
    with pytest.raises(EmbeddingBatchError):
        await provider.embed(["mismatched"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_count_mismatch_raises_batch_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"embedding": [0.0] * _DIMENSION, "index": 0},
                ],
                "model": "text-embedding-3-small",
            },
        )

    provider = _provider(transport=httpx.MockTransport(handler))
    with pytest.raises(EmbeddingBatchError):
        await provider.embed(["first", "second"])
    await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_rejects_oversized_batch() -> None:
    provider = _provider(max_batch_size=2)
    try:
        with pytest.raises(EmbeddingBatchError, match="batch_too_large"):
            await provider.embed(["one", "two", "three"])
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_budget_exhaustion_blocks_dispatch() -> None:
    provider = _provider(
        budget_tokens=4,
        budget_window_seconds=3600.0,
    )
    try:
        with pytest.raises(EmbeddingBudgetExceededError):
            await provider.embed(["this input exceeds the four-token cap"])
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_circuit_opens_after_failure_threshold() -> None:
    transport = _embeddings_handler(status=503)
    provider = _provider(
        transport=transport,
        circuit_failure_threshold=2,
        circuit_recovery_seconds=60.0,
    )
    try:
        for _ in range(2):
            with pytest.raises(EmbeddingTransientError):
                await provider.embed(["boom"])
        with pytest.raises(EmbeddingCircuitOpenError):
            await provider.embed(["after-open"])
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_circuit_recovers_after_window() -> None:
    provider = _provider(
        transport=_embeddings_handler(status=503),
        circuit_failure_threshold=1,
        circuit_recovery_seconds=0.05,
    )
    try:
        with pytest.raises(EmbeddingTransientError):
            await provider.embed(["first-failure"])
        await asyncio.sleep(0.1)
        # Switch to a working transport by replacing the client; the circuit
        # should transition through half-open and close on success.
        await provider._client.aclose()  # noqa: SLF001
        provider._client = httpx.AsyncClient(transport=_embeddings_handler())  # noqa: SLF001
        vectors = await provider.embed(["recovered"])
        assert len(vectors[0]) == _DIMENSION
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_embedding_provider_model_key_embeds_dimension() -> None:
    provider = _provider(dimension=512)
    try:
        assert provider.model_key == "text-embedding-3-small@512"
        assert provider.dimension == 512
    finally:
        await provider.aclose()


def test_embedding_provider_configuration_validates_inputs() -> None:
    with pytest.raises(EmbeddingConfigurationError):
        OpenAICompatibleEmbeddingProvider(
            api_key=None,
            base_url="https://api.openai.com/v1",
            model="text-embedding-3-small",
        )
    with pytest.raises(EmbeddingConfigurationError):
        OpenAICompatibleEmbeddingProvider(
            api_key="key",
            base_url="ftp://example.test",
            model="text-embedding-3-small",
        )
    with pytest.raises(EmbeddingConfigurationError):
        OpenAICompatibleEmbeddingProvider(
            api_key="key",
            base_url="https://api.openai.com/v1",
            model="",
        )
    with pytest.raises(EmbeddingConfigurationError):
        OpenAICompatibleEmbeddingProvider(
            api_key="key",
            base_url="https://api.openai.com/v1",
            model="text-embedding-3-small",
            dimension=0,
        )


# --------------------------------------------------------------------------- #
# Optional live call against the real OpenAI-compatible endpoint.             #
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.environ.get("EMBEDDING_LIVE_API_KEY"),
    reason="EMBEDDING_LIVE_API_KEY not set; live call skipped",
)
async def test_embedding_live_call_with_cost_cap() -> None:
    api_key = os.environ["EMBEDDING_LIVE_API_KEY"]
    base_url = os.environ.get("EMBEDDING_LIVE_BASE_URL", "https://api.openai.com/v1")
    model = os.environ.get("EMBEDDING_LIVE_MODEL", "text-embedding-3-small")
    provider = OpenAICompatibleEmbeddingProvider(
        api_key=api_key,
        base_url=base_url,
        model=model,
        dimension=int(os.environ.get("EMBEDDING_LIVE_DIMENSION", _DIMENSION)),
        timeout_seconds=15.0,
        max_connections=2,
        budget_tokens=10_000,
        budget_window_seconds=60.0,
        circuit_failure_threshold=1,
        circuit_recovery_seconds=60.0,
    )
    try:
        vectors = await provider.embed(["integration smoke test", "second chunk"])
    finally:
        await provider.aclose()
    assert len(vectors) == 2
    assert all(len(vector) == provider.dimension for vector in vectors)
