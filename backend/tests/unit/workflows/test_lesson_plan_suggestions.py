from __future__ import annotations

import json

import pytest

from teaching_learning.providers.chat import ChatResponseError
from teaching_learning.tasks.schemas import LessonPlanSuggestionResponse
from teaching_learning.workflows.lesson_plan_suggestions import (
    generate_lesson_plan_suggestion,
)


class RecordingProvider:
    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.messages: list[list[dict[str, str]]] = []

    async def ainvoke(self, messages: list[dict[str, str]]) -> str:
        self.messages.append(messages)
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_lesson_plan_suggestion_uses_selected_material_context() -> None:
    provider = RecordingProvider(
        [
            json.dumps(
                {
                    "topic": "牛顿第二定律的生活应用",
                    "reference_content": "使用讲义中的受力案例组织探究活动。",
                },
                ensure_ascii=False,
            )
        ]
    )

    result = await generate_lesson_plan_suggestion(
        provider=provider,
        course={"name": "高中物理", "subject": "物理", "grade": "高一"},
        selected_materials=[
            {"filename": "牛顿定律讲义.pdf", "content": "F 等于 ma。"}
        ],
        topic="",
        reference_content="",
    )

    assert result == LessonPlanSuggestionResponse(
        topic="牛顿第二定律的生活应用",
        reference_content="使用讲义中的受力案例组织探究活动。",
    )
    assert "牛顿定律讲义.pdf" in provider.messages[0][1]["content"]


@pytest.mark.asyncio
async def test_lesson_plan_suggestion_repairs_invalid_json_once() -> None:
    provider = RecordingProvider(
        [
            "not-json",
            '{"topic":"向心力","reference_content":"从圆周运动实例导入。"}',
        ]
    )

    result = await generate_lesson_plan_suggestion(
        provider=provider,
        course={"name": "物理", "subject": "物理", "grade": "高一"},
        selected_materials=[],
        topic="圆周运动",
        reference_content="",
    )

    assert result.topic == "向心力"
    assert len(provider.messages) == 2


@pytest.mark.asyncio
async def test_lesson_plan_suggestion_rejects_two_invalid_responses() -> None:
    provider = RecordingProvider(["invalid", "still-invalid"])

    with pytest.raises(ChatResponseError, match="invalid_lesson_plan_suggestion"):
        await generate_lesson_plan_suggestion(
            provider=provider,
            course={"name": "物理", "subject": "物理", "grade": "高一"},
            selected_materials=[],
            topic="",
            reference_content="",
        )
