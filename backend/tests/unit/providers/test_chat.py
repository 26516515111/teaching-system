import json

import httpx
import pytest
from pydantic import SecretStr

from teaching_learning.providers.chat import (
    ChatConfigurationError,
    ChatRateLimitError,
    ChatResponseError,
    ChatTimeoutError,
    ChatTransientError,
    OpenAICompatibleChatProvider,
)


class OversizedStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        for _ in range(1025):
            yield b"x" * 1024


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
async def test_chat_response_body_has_a_hard_limit() -> None:
    adapter = provider(lambda request: httpx.Response(200, stream=OversizedStream()))
    with pytest.raises(ChatResponseError, match="chat_response_too_large"):
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    await adapter.aclose()


@pytest.mark.asyncio
async def test_chat_message_content_has_a_hard_limit() -> None:
    adapter = provider(
        lambda request: httpx.Response(
            200,
            json={"choices": [{"message": {"content": "x" * 200_001}}]},
        )
    )
    with pytest.raises(ChatResponseError, match="invalid_chat_response"):
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error_type", "message"),
    [
        (400, ChatResponseError, "chat_provider_error"),
        (401, ChatResponseError, "chat_provider_error"),
        (408, ChatTransientError, "chat_provider_error"),
        (429, ChatRateLimitError, "chat_rate_limited"),
        (500, ChatTransientError, "chat_provider_error"),
    ],
)
async def test_chat_http_errors_are_stable(status, error_type, message) -> None:
    adapter = provider(lambda request: httpx.Response(status, json={"secret": "x"}))
    with pytest.raises(error_type, match=message) as raised:
        await adapter.ainvoke([{"role": "user", "content": "hello"}])
    assert type(raised.value) is error_type
    await adapter.aclose()


@pytest.mark.asyncio
async def test_openai_compatible_chat_flattens_content_parts() -> None:
    adapter = provider(
        lambda request: httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "{\"title\":"},
                                {"type": "text", "text": "\"复习\"}"},
                            ]
                        }
                    }
                ]
            },
        )
    )
    assert await adapter.ainvoke([{"role": "user", "content": "hello"}]) == (
        '{"title":"复习"}'
    )
    await adapter.aclose()


@pytest.mark.asyncio
async def test_chat_normalizes_langchain_roles_for_openai_compatible_api() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert [message["role"] for message in payload["messages"]] == [
            "system",
            "user",
            "assistant",
        ]
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]}
        )

    adapter = provider(handler)
    assert (
        await adapter.ainvoke(
            [
                {"role": "system", "content": "rules"},
                {"role": "human", "content": "question"},
                {"role": "ai", "content": "answer"},
            ]
        )
        == "ok"
    )
    await adapter.aclose()


@pytest.mark.asyncio
async def test_chat_http_400_preserves_safe_provider_detail() -> None:
    adapter = provider(
        lambda request: httpx.Response(
            400,
            json={"error": {"message": "context length exceeded", "code": "too_long"}},
        )
    )
    with pytest.raises(
        ChatResponseError, match="chat_provider_error:400:context length exceeded"
    ):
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


def test_chat_adapter_rejects_insecure_base_url() -> None:
    with pytest.raises(ChatConfigurationError, match="chat_base_url_must_use_https"):
        OpenAICompatibleChatProvider(
            api_key="test-key",
            base_url="http://chat.example.test/v1",
            model="test-model",
        )


def test_chat_adapter_keeps_api_key_wrapped() -> None:
    adapter = OpenAICompatibleChatProvider(
        api_key=SecretStr("credential-secret"),
        base_url="https://chat.example.test/v1",
        model="test-model",
    )
    assert isinstance(adapter._api_key, SecretStr)
    assert "credential-secret" not in repr(vars(adapter))


@pytest.mark.asyncio
async def test_chat_adapter_only_closes_owned_client() -> None:
    shared = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: None))
    injected = OpenAICompatibleChatProvider(
        api_key="test-key",
        base_url="https://chat.example.test/v1",
        model="test-model",
        client=shared,
    )
    await injected.aclose()
    assert shared.is_closed is False
    await shared.aclose()

    owned = OpenAICompatibleChatProvider(
        api_key="test-key",
        base_url="https://chat.example.test/v1",
        model="test-model",
    )
    owned_client = owned._client
    await owned.aclose()
    assert owned_client.is_closed is True
