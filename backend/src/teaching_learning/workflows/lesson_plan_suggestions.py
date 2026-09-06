"""为教案创建表单生成结构化 AI 提示。"""

from __future__ import annotations

import json
from collections.abc import Mapping

from pydantic import ValidationError

from teaching_learning.providers.chat import ChatProvider, ChatResponseError
from teaching_learning.tasks.schemas import LessonPlanSuggestionResponse


async def generate_lesson_plan_suggestion(
    *,
    provider: ChatProvider,
    course: Mapping[str, str],
    selected_materials: list[dict[str, str]],
    topic: str,
    reference_content: str,
) -> LessonPlanSuggestionResponse:
    """输入课程和所选资料，输出可编辑的主题与参考内容提示。"""

    prompt = json.dumps(
        {
            "response_schema": "lesson_plan_suggestion",
            "instruction": (
                "根据课程、教师草稿和所选资料，提出一个具体中文教案主题，"
                "并整理一段可直接编辑的中文参考内容。只返回 JSON："
                '{"topic":"...","reference_content":"..."}。'
                "不要虚构资料中不存在的事实。"
            ),
            "course": dict(course),
            "current_draft": {
                "topic": topic,
                "reference_content": reference_content,
            },
            "selected_materials": selected_materials,
        },
        ensure_ascii=False,
    )
    messages = [
        {
            "role": "system",
            "content": "你是中文教师备课助手，只返回符合指定结构的 JSON。",
        },
        {"role": "user", "content": prompt},
    ]
    # Provider 输出是不可信文本；最多修复一次，避免请求线程无限重试。
    for attempt in range(2):
        raw = await provider.ainvoke(messages)
        try:
            return LessonPlanSuggestionResponse.model_validate_json(raw)
        except ValidationError as error:
            if attempt:
                raise ChatResponseError("invalid_lesson_plan_suggestion") from error
            messages = [
                *messages,
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        "上一次输出不符合协议。只返回包含非空 topic 和 "
                        "reference_content 的合法 JSON。"
                    ),
                },
            ]
    raise AssertionError("unreachable")
