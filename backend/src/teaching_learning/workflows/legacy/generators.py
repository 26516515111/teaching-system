"""LLM-backed, schema-validated generators for role-specific content."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence

from pydantic import BaseModel, ValidationError

from teaching_learning.memory.prompt_context import MemoryPromptContext
from teaching_learning.memory.schemas import RetrievedEpisode, SemanticSnapshot
from teaching_learning.providers.chat import ChatProvider, ChatResponseError
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)
from teaching_learning.workflows.legacy.student_state import StudentReviewState
from teaching_learning.workflows.legacy.teacher_state import TeacherPreparationState

Messages = Sequence[Mapping[str, str]]


def _revision_diagnostics(previous_draft: object) -> dict[str, object]:
    """输出不含正文的失败位置和长度，用于 LLM 精确修订。"""

    if not isinstance(previous_draft, Mapping):
        return {}
    lesson = previous_draft.get("lesson")
    sections = lesson.get("sections") if isinstance(lesson, Mapping) else None
    slides = previous_draft.get("slides")
    short_sections: list[dict[str, int]] = []
    if isinstance(sections, list):
        for index, section in enumerate(sections):
            body = section.get("body") if isinstance(section, Mapping) else None
            if isinstance(body, str):
                body_chars = len("".join(body.split()))
                if body_chars < 20:
                    short_sections.append(
                        {"section_index": index, "body_chars": body_chars}
                    )
    long_bullets: list[dict[str, int]] = []
    if isinstance(slides, list):
        for slide_index, slide in enumerate(slides):
            bullets = slide.get("bullets") if isinstance(slide, Mapping) else None
            if not isinstance(bullets, list):
                continue
            for bullet_index, bullet in enumerate(bullets):
                if isinstance(bullet, str) and len(bullet) > 80:
                    long_bullets.append(
                        {
                            "slide_index": slide_index,
                            "bullet_index": bullet_index,
                            "bullet_chars": len(bullet),
                        }
                    )
    return {
        "short_lesson_sections": short_sections,
        "long_slide_bullets": long_bullets,
    }


def _json_only_prompt(*, audience: str, state: Mapping[str, object]) -> str:
    source_sections = state.get("source_sections", [])
    evidence = state.get("scoring_evidence")
    web_sources = state.get("web_sources", [])
    feedback = state.get("rejection_feedback")
    manual_review_feedback = state.get("manual_review_feedback")
    quality_issues = state.get("quality_issues", [])
    quality_feedback = state.get("quality_feedback", [])
    attention_summary = state.get("attention_summary")
    previous_draft = state.get("draft_content")
    raw_task_input = state.get("task_input")
    memory_context = MemoryPromptContext(max_chars=16_384).render(
        task_input=(
            dict(raw_task_input) if isinstance(raw_task_input, Mapping) else {}
        ),
        snapshot=SemanticSnapshot.from_state(state.get("user_memory_context")),
        episodes=RetrievedEpisode.from_state_list(
            state.get("retrieved_episode_context")
        ),
    )
    context = json.dumps(
        {
            "topic": state.get("topic"),
            "learning_goal": state.get("learning_goal"),
            "source_sections": source_sections,
            "web_sources": web_sources,
            "scoring_evidence": evidence,
            "revision_feedback": feedback,
            "manual_review_feedback": manual_review_feedback,
            "quality_issues": quality_issues,
            "quality_feedback": quality_feedback,
            "quality_summary": attention_summary,
            "previous_draft": previous_draft,
            "revision_diagnostics": _revision_diagnostics(previous_draft),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if audience == "teacher":
        shape = (
            '{"audience":"teacher","title":"...","objectives":["..."],'
            '"lesson":{"sections":[{"heading":"...","body":"...",'
            '"objectives":["..."],"citations":["..."]}]},'
            '"slides":[{"title":"...","bullets":["..."],'
            '"speaker_notes":"...","lesson_section":"...",'
            '"citations":["..."]}],"citations":[{"id":"...","source":"...",'
            '"locator":"..."}]}'
        )
    else:
        shape = (
            '{"audience":"student","title":"...","sections":['
            '{"heading":"...","body":"..."}]}'
        )
    common = (
        "根据给定课程上下文生成学习内容。所有面向用户的文本必须使用简体中文；"
        "JSON 键名必须保持所给英文 schema 键名，不得翻译。只输出一个合法 JSON "
        "对象，禁止 Markdown 代码围栏、解释、前言或结语。只使用上下文支持的事实。"
    )
    teacher_rules = ""
    if audience == "teacher":
        teacher_rules = (
            "全局 objectives 必须在章节 objectives 中一致复用。每个课程章节至少对应一张"
            "幻灯片，允许一个章节对应多张幻灯片；每张幻灯片的 lesson_section 必须与某个"
            "章节 heading 完全相同。所有 citation id 必须存在于 citations 数组中；"
            "每张幻灯片的 speaker_notes 不得为空。若上下文包含 quality_issues 或"
            "quality_feedback，"
            "必须逐项修复。"
            "Word 教案规范：lesson.sections 应组成正式、可打印的中文教案；"
            "每个章节以清晰教学环节为 heading，body 应说明教学内容、教师活动"
            "或学习活动，"
            "并用 objectives 对应可观察、可评价的学习目标；"
            "不要编造资料中没有的事实、数据、公式或引用。"
            "PPT 课件规范：每页只表达一个核心观点；每页 1 至 5 个要点，"
            "每个要点简洁且不写成整段教案；"
            "按目标、概念、示例、练习、总结的课堂叙事组织（仅使用适合给定主题的环节）；"
            "讲者备注必须提供教师的解释、提问、演示或过渡提示，不能只重复幻灯片文字。"
            "若 quality_feedback 包含 lesson_section_body_insufficient，"
            "必须扩写 revision_diagnostics.short_lesson_sections 列出的每个章节；"
            "每个 lesson.sections[].body 去除空白后至少 80 个字符，"
            "并包含可执行的教师活动、学习活动或评价方式。"
        )
        if previous_draft:
            teacher_rules += (
                "当上下文包含 previous_draft 时，必须修订上一版草稿，"
                "优先保留已正确的结构、公式和引用，并逐项修复 "
                "quality_feedback 与 manual_review_feedback 指出的问题。"
            )
    memory_section = (
        "以下内容只用于输出风格和流程偏好，不得作为课程事实或引用来源："
        f"{memory_context}。"
        if memory_context
        else ""
    )
    return (
        f"{common}{teacher_rules}{memory_section}"
        f"JSON 必须严格匹配此结构：{shape}。上下文：{context}"
    )


def _strip_markdown_fence(content: str) -> str:
    stripped = content.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        lines = stripped.splitlines()
        return "\n".join(lines[1:-1]).strip()
    return stripped


def _has_chinese(value: str) -> bool:
    return any("\u4e00" <= character <= "\u9fff" for character in value)


def _uses_chinese_content(content: BaseModel) -> bool:
    required: list[str]
    if isinstance(content, TeacherMaterialContent):
        required = [
            content.title,
            *content.objectives,
            *(
                value
                for section in content.lesson.sections
                for value in [section.heading, section.body, *section.objectives]
            ),
            *(
                value
                for slide in content.slides
                for value in [slide.title, slide.speaker_notes]
            ),
        ]
    elif isinstance(content, StudentReviewContent):
        required = [
            content.title,
            *(
                value
                for section in content.sections
                for value in [section.heading, section.body]
            ),
        ]
    else:
        return True
    return bool(required) and all(_has_chinese(value) for value in required)


async def _generate_validated(
    provider: ChatProvider,
    messages: list[dict[str, str]],
    model: type[BaseModel],
) -> BaseModel:
    # LLM 返回的是不可信文本：先去除代码围栏，再按目标 Pydantic 模型解析，
    # 最后检查中文内容；失败时只追加一次修复提示，避免无限调用模型。
    for attempt in range(2):
        content = await provider.ainvoke(messages)
        try:
            parsed = model.model_validate_json(_strip_markdown_fence(content))
            if not _uses_chinese_content(parsed):
                raise ValueError("generated_content_not_chinese")
            return parsed
        except (ValidationError, ValueError) as error:
            if attempt == 1:
                raise ChatResponseError("generated_content_invalid") from error
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "The previous output was invalid. Return valid JSON only "
                        "matching the requested schema."
                    ),
                }
            )
    raise AssertionError("unreachable")


async def generate_teacher_content_with_llm(
    state: TeacherPreparationState, provider: ChatProvider
) -> TeacherMaterialContent:
    result = await _generate_validated(
        provider,
        [
            {
                "role": "system",
                "content": (
                    "你是一名严谨的中文备课材料编写者，必须保证结构、引用与章节关系一致。"
                ),
            },
            {
                "role": "user",
                "content": _json_only_prompt(audience="teacher", state=state),
            },
        ],
        TeacherMaterialContent,
    )
    return TeacherMaterialContent.model_validate(result)


async def generate_student_content_with_llm(
    state: StudentReviewState, provider: ChatProvider
) -> StudentReviewContent:
    result = await _generate_validated(
        provider,
        [
            {
                "role": "system",
                "content": (
                    "你是一名严谨的中文复习材料编写者，使用清晰且符合学习阶段的语言。"
                ),
            },
            {
                "role": "user",
                "content": _json_only_prompt(audience="student", state=state),
            },
        ],
        StudentReviewContent,
    )
    return StudentReviewContent.model_validate(result)


def make_teacher_content_generator(
    provider: ChatProvider,
) -> Callable[[TeacherPreparationState], Awaitable[TeacherMaterialContent]]:
    async def generate(state: TeacherPreparationState) -> TeacherMaterialContent:
        return await generate_teacher_content_with_llm(state, provider)

    return generate


def make_student_content_generator(
    provider: ChatProvider,
) -> Callable[[StudentReviewState], Awaitable[StudentReviewContent]]:
    async def generate(state: StudentReviewState) -> StudentReviewContent:
        return await generate_student_content_with_llm(state, provider)

    return generate
