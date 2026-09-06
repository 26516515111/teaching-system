"""Provider construction for production and explicitly fake local runtimes."""

from __future__ import annotations

from teaching_learning.config import Settings, get_settings
from teaching_learning.providers.chat import ChatProvider, OpenAICompatibleChatProvider
from teaching_learning.providers.embeddings import EmbeddingProvider
from teaching_learning.providers.embeddings_openai import (
    OpenAICompatibleEmbeddingProvider,
)
from teaching_learning.providers.fake import (
    FakeChatProvider,
    FakeEmbeddingProvider,
    FakeObjectStorage,
    FakeSearchProvider,
)
from teaching_learning.providers.llm_factory import LLMFactory
from teaching_learning.providers.search import SearchProvider, TavilySearchProvider
from teaching_learning.providers.storage import LocalObjectStorage, ObjectStorage
from teaching_learning.providers.storage_s3 import S3ObjectStorage

_CHAT_FACTORIES: dict[int, LLMFactory] = {}


def chat_provider(settings: Settings | None = None) -> ChatProvider:
    config = settings or get_settings()
    if config.fake_providers:
        return FakeChatProvider()
    factory = _CHAT_FACTORIES.get(id(config))
    if factory is None:
        factory = LLMFactory(
            provider_builder=lambda: OpenAICompatibleChatProvider(
                api_key=config.chat_api_key,
                base_url=config.chat_base_url,
                model=config.chat_model,
                timeout_seconds=config.chat_timeout_seconds,
                max_connections=config.chat_max_connections,
                max_output_tokens=config.chat_max_output_tokens,
            ),
            max_retries=config.chat_max_retries,
            initial_delay=config.chat_retry_initial_delay_seconds,
            backoff_multiplier=config.chat_retry_backoff_multiplier,
            max_delay=config.chat_retry_max_delay_seconds,
            failure_threshold=config.chat_circuit_failure_threshold,
            recovery_seconds=config.chat_circuit_recovery_seconds,
        )
        _CHAT_FACTORIES[id(config)] = factory
    return factory.build(
        f"openai-compatible:{config.chat_base_url}:{config.chat_model}"
    )


def embedding_provider(
    settings: Settings | None = None,
) -> EmbeddingProvider:
    config = settings or get_settings()
    if config.fake_providers:
        return FakeEmbeddingProvider()
    api_key = config.embedding_api_key
    if api_key is None or not api_key.get_secret_value():
        raise RuntimeError("embedding_api_key_required_when_fake_providers_disabled")
    return OpenAICompatibleEmbeddingProvider(
        api_key=api_key,
        base_url=config.embedding_base_url,
        model=config.embedding_model,
        dimension=config.embedding_dimension,
        send_dimensions=config.embedding_send_dimensions,
        timeout_seconds=config.embedding_timeout_seconds,
        max_connections=config.embedding_max_connections,
        max_batch_size=config.embedding_max_batch_size,
        max_input_chars_per_request=config.embedding_max_input_chars_per_request,
        budget_tokens=config.embedding_budget_tokens,
        budget_window_seconds=config.embedding_budget_window_seconds,
        circuit_failure_threshold=config.embedding_circuit_failure_threshold,
        circuit_recovery_seconds=config.embedding_circuit_recovery_seconds,
    )


def search_provider(settings: Settings | None = None) -> SearchProvider:
    config = settings or get_settings()
    if config.fake_providers:
        return FakeSearchProvider()
    return TavilySearchProvider(
        api_key=config.tavily_api_key,
        base_url=config.tavily_base_url,
        timeout_seconds=config.search_timeout_seconds,
        max_connections=config.search_max_connections,
    )


def object_storage(
    settings: Settings | None = None,
) -> ObjectStorage:
    config = settings or get_settings()
    if config.fake_providers or config.storage_backend == "local":
        if config.fake_providers:
            return FakeObjectStorage(config.storage_root)
        return LocalObjectStorage(config.storage_root)
    access_key = config.storage_s3_access_key_id
    secret_key = config.storage_s3_secret_access_key
    if access_key is None or secret_key is None:
        raise RuntimeError("storage_s3_credentials_required_when_backend_is_s3")
    if not config.storage_s3_bucket:
        raise RuntimeError("storage_s3_bucket_required_when_backend_is_s3")
    return S3ObjectStorage(
        endpoint_url=config.storage_s3_endpoint_url,
        bucket=config.storage_s3_bucket,
        access_key_id=access_key.get_secret_value(),
        secret_access_key=secret_key.get_secret_value(),
        region=config.storage_s3_region,
        use_tls=config.storage_s3_use_tls,
        use_path_style=config.storage_s3_use_path_style,
        connect_timeout_seconds=config.storage_s3_connect_timeout_seconds,
        read_timeout_seconds=config.storage_s3_read_timeout_seconds,
        max_pool_connections=config.storage_s3_max_pool_connections,
    )
