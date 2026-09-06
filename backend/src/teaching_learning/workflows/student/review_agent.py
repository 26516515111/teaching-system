"""Prompt, parser, and provider adapters for the student Review Agent."""

from __future__ import annotations

import json
from collections.abc import Awaitable
from typing import Protocol

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate

from teaching_learning.providers.chat import ChatProvider, ChatResponseError
from teaching_learning.workflows.content_models import StudentReviewContent

REVIEW_SYSTEM_PROMPT = """你是中文学习辅导 Review Agent。
理论框架：Mayer SOI 信息加工理论（Selecting → Organizing → Integrating）。
通过选择关键信息、组织知识结构、整合新旧知识，促进理解、迁移与长期保持。
最终生成前端可直接渲染的 StudentReviewContent 结构化复习文档。"""
REVIEW_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", REVIEW_SYSTEM_PROMPT),
        (
            "human",
            """## 复习任务
{learning_goal}

## 资料范围
- 知识库范围：{retrieval_scope}
- 可检索资料：{selected_documents}

## 授权 evidence
{evidence}

## 学习画像
{learning_profile}

## 生成要求
- 仅依据授权 evidence，按需结合学生学习画像调整复习重点。
- 内容准确、清晰、可执行，不虚构学习数据或进行能力贴标签。
- 输出可由前端直接渲染的完整复习文档。

## 本轮修订反馈
{revision_feedback}

## 输出契约
{format_instructions}

## 输出示例
{output_example}""",
        ),
    ]
)
REVIEW_OUTPUT_PARSER = PydanticOutputParser(pydantic_object=StudentReviewContent)
REVIEW_OUTPUT_EXAMPLE = json.dumps(
    {
        "audience": "student",
        "title": "向量的基本概念",
        "sections": [
            {
                "heading": "核心概念",
                "body": "向量同时具有大小和方向。先尝试回忆定义，再核对课程解释。",
            },
            {
                "heading": "概念联系",
                "body": "将向量的几何表示与分量表示联系起来，并解释两者如何互相转换。",
            },
        ],
    },
    ensure_ascii=False,
    separators=(",", ":"),
)


class ReviewGenerator(Protocol):
    def __call__(self, **kwargs: object) -> Awaitable[StudentReviewContent]: ...


class ChatReviewGenerator:
    def __init__(self, provider: ChatProvider) -> None:
        self._provider = provider

    async def __call__(self, **kwargs: object) -> StudentReviewContent:
        messages = [
            {"role": message.type, "content": str(message.content)}
            for message in REVIEW_PROMPT.format_messages(
                **kwargs,
                format_instructions=REVIEW_OUTPUT_PARSER.get_format_instructions(),
                output_example=REVIEW_OUTPUT_EXAMPLE,
            )
        ]
        raw = await self._provider.ainvoke(messages)
        try:
            return REVIEW_OUTPUT_PARSER.parse(raw)
        except Exception as error:
            raise ChatResponseError("invalid_review_response") from error


async def deterministic_review_generator(**kwargs: object) -> StudentReviewContent:
    evidence = kwargs.get("evidence")
    rows = evidence if isinstance(evidence, list) else []
    sections = []
    for row in rows[:10]:
        if isinstance(row, dict):
            heading = str(row.get("heading") or row.get("source") or "课程要点")
            body = str(row.get("body") or row.get("content") or "").strip()
            if body:
                sections.append({"heading": heading, "body": body})
    return StudentReviewContent(
        audience="student",
        title=str(kwargs.get("learning_goal") or "课程复习"),
        sections=sections,
    )
