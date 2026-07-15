import httpx
import pytest

from teaching_learning.providers.chat import (
    ChatConfigurationError,
    ChatRateLimitError,
    ChatResponseError,
    ChatTimeoutError,
    OpenAICompatibleChatProvider,
)


def provider(handler, *, api_key="test-key"):
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    return OpenAICompatibleChatProvider(
        api_key=api_key,
        base_url="https://chat.example.test/v1",
        model="test-model",
        client=client,
    )


@pytest.mark.asyncio
async def test_openai_compatible_chat_returns_message_content() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"ok":true}'}}]}
        )

    adapter = provider(handler)
    assert await adapter.ainvoke([{"role": "user", "content": "hello"}]) == (
        '{"ok":true}'
    )
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [{}, {"choices": []}, {"choices": [{}]}, {"choices": [{"message": {}}]}],
)
async def test_invalid_chat_payload_raises_stable_error(payload: object) -> None:
    adapter = provider(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(ChatResponseError, match="invalid_chat_response"):
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    await adapter.aclose()


@pytest.mark.asyncio
async def test_invalid_chat_json_raises_stable_error() -> None:
    adapter = provider(lambda request: httpx.Response(200, content=b"not-json"))
    with pytest.raises(ChatResponseError, match="invalid_chat_response"):
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error_type", "message"),
    [
        (429, ChatRateLimitError, "chat_rate_limited"),
        (500, ChatResponseError, "chat_provider_error"),
    ],
)
async def test_chat_http_errors_are_stable(status, error_type, message) -> None:
    adapter = provider(lambda request: httpx.Response(status, json={"secret": "x"}))
    with pytest.raises(error_type, match=message):
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    await adapter.aclose()


@pytest.mark.asyncio
async def test_chat_timeout_is_stable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("provider detail", request=request)

    adapter = provider(handler)
    with pytest.raises(ChatTimeoutError, match="chat_timeout"):
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    await adapter.aclose()


def test_chat_adapter_requires_key_only_when_constructed() -> None:
    with pytest.raises(ChatConfigurationError, match="chat_api_key_missing"):
        OpenAICompatibleChatProvider(
            api_key=None,
            base_url="https://chat.example.test/v1",
            model="test-model",
        )
