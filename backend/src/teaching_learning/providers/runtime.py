"""Provider construction for production and explicitly fake local runtimes."""

from teaching_learning.config import Settings, get_settings
from teaching_learning.providers.chat import OpenAICompatibleChatProvider
from teaching_learning.providers.fake import (
    FakeChatProvider,
    FakeEmbeddingProvider,
    FakeObjectStorage,
    FakeSearchProvider,
)
from teaching_learning.providers.search import TavilySearchProvider
from teaching_learning.providers.storage import LocalObjectStorage


def chat_provider(settings: Settings | None = None) -> object:
    config = settings or get_settings()
    if config.fake_providers:
        return FakeChatProvider()
    return OpenAICompatibleChatProvider(
        api_key=config.chat_api_key,
        base_url=config.chat_base_url,
        model=config.chat_model,
        timeout_seconds=config.chat_timeout_seconds,
        max_connections=config.chat_max_connections,
    )


def embedding_provider(settings: Settings | None = None) -> FakeEmbeddingProvider:
    config = settings or get_settings()
    if not config.fake_providers:
        raise RuntimeError("production_embedding_provider_not_configured")
    return FakeEmbeddingProvider()


def search_provider(settings: Settings | None = None) -> object:
    config = settings or get_settings()
    if config.fake_providers:
        return FakeSearchProvider()
    return TavilySearchProvider(
        api_key=config.tavily_api_key,
        base_url=config.tavily_base_url,
        timeout_seconds=config.search_timeout_seconds,
        max_connections=config.search_max_connections,
    )


def object_storage(settings: Settings | None = None) -> LocalObjectStorage:
    config = settings or get_settings()
    if config.fake_providers:
        return FakeObjectStorage(config.storage_root)
    return LocalObjectStorage(config.storage_root)
