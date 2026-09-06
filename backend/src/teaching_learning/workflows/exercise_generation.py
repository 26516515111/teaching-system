"""课程上下文加载和可评分题目的 Provider adapter。"""

from __future__ import annotations

import json
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select

from teaching_learning.db import get_sessionmaker
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.providers.chat import ChatProvider, ChatResponseError
from teaching_learning.providers.embeddings import EmbeddingProvider
from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft
from teaching_learning.workflows.teacher.question_agent import (
    QUESTION_OUTPUT_EXAMPLE,
    QUESTION_OUTPUT_PARSER,
    QUESTION_PROMPT,
    GeneratedExerciseSet,
)


class SqlCourseContextLoader:
    """按课程边界加载已完成摄取的资料片段。"""

    def __init__(self, embedding_provider: EmbeddingProvider) -> None:
        self._embedding_provider = embedding_provider

    async def __call__(
        self,
        *,
        course_id: UUID,
        material_ids: list[UUID],
        knowledge_point_ids: list[UUID],
    ) -> list[dict[str, str]]:
        # 输入课程、资料或知识点选择；输出最多 20 个可追溯片段；下一跳生成题目。
        async with get_sessionmaker()() as session:
            statement = (
                select(DocumentChunk, Document.original_filename)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(
                    Document.course_id == course_id,
                    Document.state == DocumentState.READY,
                )
            )
            if material_ids:
                statement = statement.where(Document.id.in_(material_ids)).order_by(
                    Document.id, DocumentChunk.ordinal
                )
            elif knowledge_point_ids:
                query_text = " ".join(str(item) for item in knowledge_point_ids)
                vector = (await self._embedding_provider.embed([query_text]))[0]
                statement = statement.order_by(
                    DocumentChunk.embedding.cosine_distance(vector)
                )
            else:
                statement = statement.order_by(Document.id, DocumentChunk.ordinal)
            rows = (await session.execute(statement.limit(20))).all()
        if not rows:
            raise ValueError("exercise_context_not_found")
        return [
            {
                "heading": f"{filename} #{chunk.ordinal + 1}",
                "body": chunk.text,
                "document_id": str(chunk.document_id),
                "chunk_id": str(chunk.id),
            }
            for chunk, filename in rows
        ]


class ChatExerciseGenerator:
    """用严格 JSON 协议调用聊天 Provider，并允许一次格式修复。"""

    def __init__(self, provider: ChatProvider) -> None:
        self._provider = provider

    async def __call__(
        self,
        *,
        context_chunks: list[dict[str, object]],
        question_types: list[str],
        difficulty: str,
        question_count: int,
        memory_context: str = "",
    ) -> list[ExerciseDraft]:
        # 输入可信课程片段和出题参数；输出严格可评分题目；下一跳持久化题目集。
        output_schema = GeneratedExerciseSet.model_json_schema()
        output_schema_json = json.dumps(
            output_schema, ensure_ascii=False, separators=(",", ":")
        )
        messages = [
            {"role": message.type, "content": str(message.content)}
            for message in QUESTION_PROMPT.format_messages(
                question_requirement="生成学生自主练习",
                question_types=question_types or ["objective", "subjective"],
                question_count=question_count,
                difficulty_requirement=difficulty,
                bloom_targets="按题型选择合法 RBT 层级",
                retrieval_scope="当前课程授权范围",
                selected_documents=context_chunks,
                revision_feedback=memory_context,
                format_instructions=QUESTION_OUTPUT_PARSER.get_format_instructions(),
                output_example=QUESTION_OUTPUT_EXAMPLE,
            )
        ]
        raw = await self._provider.ainvoke(messages)
        for attempt in range(2):
            try:
                result = GeneratedExerciseSet.model_validate_json(raw)
                if len(result.questions) != question_count:
                    raise ValueError("exercise_count_mismatch")
                return result.questions
            except (ValidationError, ValueError) as error:
                if attempt:
                    raise ChatResponseError("invalid_exercise_response") from error
                raw = await self._provider.ainvoke(
                    [
                        *messages,
                        {"role": "assistant", "content": raw},
                        {
                            "role": "user",
                            "content": (
                                "返回内容不符合协议。只返回恰好 "
                                f"{question_count} 道题的合法 JSON，"
                                "不要解释或使用 Markdown。"
                                "客观题 standard_answer 必须逐字等于 options 中的完整"
                                "字符串，"
                                "不能只返回 A/B/C/D；主观题必须提供 rubric。"
                                "字段名称和类型必须完全匹配以下 JSON Schema：\n"
                                f"{output_schema_json}"
                            ),
                        },
                    ]
                )
        raise AssertionError("unreachable")


class DeterministicExerciseGenerator:
    """离线环境根据真实检索片段生成稳定、可评分的题目。"""

    async def __call__(
        self,
        *,
        context_chunks: list[dict[str, object]],
        question_types: list[str],
        difficulty: str,
        question_count: int,
        memory_context: str = "",
    ) -> list[ExerciseDraft]:
        del difficulty, memory_context
        if not context_chunks:
            raise ValueError("exercise_context_not_found")
        kinds = [item for item in question_types if item in {"objective", "subjective"}]
        kinds = kinds or ["objective"]
        questions: list[ExerciseDraft] = []
        for index in range(question_count):
            chunk = context_chunks[index % len(context_chunks)]
            body = str(chunk.get("body", "")).strip()
            heading = str(chunk.get("heading", "课程资料")).strip() or "课程资料"
            if not body:
                raise ValueError("exercise_context_not_found")
            kind = kinds[index % len(kinds)]
            evidence = body[:500]
            if kind == "subjective":
                questions.append(
                    ExerciseDraft(
                        exercise_type="subjective",
                        prompt=f"请根据“{heading}”概括核心内容并说明依据。",
                        standard_answer=evidence,
                        rubric={
                            "evidence": evidence,
                            "criteria": ["核心内容", "资料依据"],
                        },
                        knowledge_point=heading[:200],
                        max_score=Decimal("10"),
                    )
                )
            else:
                questions.append(
                    ExerciseDraft(
                        exercise_type="objective",
                        prompt=f"以下哪一项来自“{heading}”的课程资料？",
                        options=[evidence, "以上资料未涉及该内容"],
                        standard_answer=evidence,
                        knowledge_point=heading[:200],
                        max_score=Decimal("5"),
                    )
                )
        return questions
