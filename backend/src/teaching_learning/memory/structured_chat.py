"""Strict Pydantic structured-output adapter."""

import json
from collections.abc import Mapping, Sequence
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from teaching_learning.providers.chat import ChatProvider

T = TypeVar("T", bound=BaseModel)


class StructuredChatProvider(Protocol):
    async def ainvoke_structured(
        self, *, messages: Sequence[Mapping[str, str]], output_model: type[T]
    ) -> T: ...


class PydanticStructuredChatAdapter:
    def __init__(self, chat: ChatProvider) -> None:
        self._chat = chat

    async def ainvoke_structured(
        self, *, messages: Sequence[Mapping[str, str]], output_model: type[T]
    ) -> T:
        instruction = {
            "role": "system",
            "content": "只返回满足以下 JSON Schema 的 JSON："
            + json.dumps(output_model.model_json_schema(), ensure_ascii=False),
        }
        normalized = [dict(message) for message in messages]
        raw = await self._chat.ainvoke([instruction, *normalized])
        try:
            return output_model.model_validate_json(raw)
        except ValidationError:
            repaired = await self._chat.ainvoke(
                [
                    instruction,
                    *normalized,
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": "上次输出不符合 Schema。只返回修正后的 JSON。",
                    },
                ]
            )
            return output_model.model_validate_json(repaired)
