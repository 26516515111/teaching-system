"""Opt-in live check for the configured OpenAI-compatible chat API."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest

from teaching_learning.config import Settings
from teaching_learning.providers.chat import OpenAICompatibleChatProvider
from teaching_learning.providers.runtime import chat_provider


@pytest.mark.asyncio
async def test_configured_llm_accepts_and_returns_unique_input() -> None:
    """Prove that the active configuration reaches a real LLM endpoint."""
    if os.getenv("RUN_LIVE_LLM_TEST") != "1":
        pytest.skip("set RUN_LIVE_LLM_TEST=1 to call the configured LLM API")

    settings = Settings()
    assert settings.fake_providers is False, (
        "active configuration uses FakeChatProvider; set FAKE_PROVIDERS=false"
    )

    provider = chat_provider(settings)
    assert isinstance(provider, OpenAICompatibleChatProvider)
    marker = f"LLM-RECEIVE-{uuid4().hex[:12]}"
    try:
        response = await provider.ainvoke(
            [
                {
                    "role": "user",
                    "content": (
                        f"Reply with exactly this marker and nothing else: {marker}"
                    ),
                }
            ]
        )
    finally:
        await provider.aclose()

    assert response.strip() == marker
