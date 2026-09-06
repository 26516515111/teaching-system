from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)
from teaching_learning.workflows.legacy.generators import (
    generate_student_content_with_llm,
    generate_teacher_content_with_llm,
)
from tests.fakes import FakeChatProvider


def teacher_payload() -> dict[str, object]:
    return {
        "audience": "teacher",
        "title": "牛顿第二定律课程",
        "objectives": ["解释力与加速度的关系"],
        "lesson": {
            "sections": [
                {
                    "heading": "概念讲解",
                    "body": "联系力、质量与加速度。",
                    "objectives": ["解释力与加速度的关系"],
                    "citations": ["course-1"],
                }
            ]
        },
        "slides": [
            {
                "title": "力与加速度",
                "bullets": ["F = ma"],
                "speaker_notes": "演示一道计算例题。",
                "lesson_section": "概念讲解",
                "citations": ["course-1"],
            }
        ],
        "citations": [
            {"id": "course-1", "source": "Course notes", "locator": "page 2"}
        ],
    }


async def test_teacher_generator_calls_chat_and_validates_structured_content() -> None:
    provider = FakeChatProvider([__import__("json").dumps(teacher_payload())])

    result = await generate_teacher_content_with_llm(
        {
            "topic": "Newton laws",
            "source_sections": [{"heading": "Notes", "body": "F = ma"}],
        },
        provider,
    )

    assert isinstance(result, TeacherMaterialContent)
    assert result.audience == "teacher"
    assert len(provider.calls) == 1
    assert provider.calls[0][0]["role"] == "system"


async def test_student_generator_retries_once_after_invalid_json() -> None:
    provider = FakeChatProvider(
        [
            "not json",
            (
                '{"audience":"student","title":"力学复习","sections":['
                '{"heading":"核心概念","body":"力会改变物体的运动状态。"}]}'
            ),
        ]
    )

    result = await generate_student_content_with_llm(
        {
            "learning_goal": "Review force",
            "source_sections": [{"heading": "Core", "body": "Force changes motion."}],
        },
        provider,
    )

    assert isinstance(result, StudentReviewContent)
    assert len(provider.calls) == 2
    assert "valid JSON" in provider.calls[1][-1]["content"]


async def test_generator_injects_manual_review_feedback_into_prompt() -> None:
    provider = FakeChatProvider([__import__("json").dumps(teacher_payload())])

    await generate_teacher_content_with_llm(
        {
            "topic": "Newton laws",
            "manual_review_feedback": "Keep every equation and verify citations.",
        },
        provider,
    )

    assert (
        "Keep every equation and verify citations." in provider.calls[0][1]["content"]
    )


async def test_teacher_revision_prompt_includes_failed_draft() -> None:
    provider = FakeChatProvider([__import__("json").dumps(teacher_payload())])
    failed_draft = teacher_payload()
    failed_draft["slides"][0]["bullets"] = ["x" * 81]  # type: ignore[index]

    await generate_teacher_content_with_llm(
        {
            "topic": "牛顿定律",
            "draft_content": failed_draft,
            "quality_feedback": ["slide_bullet_too_long"],
            "manual_review_feedback": "拆分过长要点，保留公式。",
        },
        provider,
    )

    prompt = provider.calls[0][1]["content"]
    assert '"previous_draft"' in prompt
    assert "slide_bullet_too_long" in prompt
    assert "拆分过长要点，保留公式。" in prompt
    assert "修订上一版草稿" in prompt


async def test_short_lesson_revision_prompt_identifies_sections_and_minimum() -> None:
    provider = FakeChatProvider([__import__("json").dumps(teacher_payload())])
    failed_draft = teacher_payload()
    failed_draft["lesson"]["sections"][0]["body"] = "太短"  # type: ignore[index]

    await generate_teacher_content_with_llm(
        {
            "topic": "牛顿定律",
            "draft_content": failed_draft,
            "quality_feedback": ["lesson_section_body_insufficient"],
        },
        provider,
    )

    prompt = provider.calls[0][1]["content"]
    assert '"short_lesson_sections":[{"section_index":0,"body_chars":2}]' in prompt
    assert "lesson.sections[].body 去除空白后至少 80 个字符" in prompt


async def test_teacher_prompt_requires_orderly_chinese_json() -> None:
    provider = FakeChatProvider([__import__("json").dumps(teacher_payload())])

    await generate_teacher_content_with_llm(
        {
            "topic": "牛顿定律",
            "quality_issues": [
                "lesson_section_without_slide",
                "slide_section_unknown",
            ],
            "attention_summary": "草稿质量检查未通过：部分章节没有对应幻灯片。",
        },
        provider,
    )

    prompt = "\n".join(message["content"] for message in provider.calls[0])
    assert "简体中文" in prompt
    assert "JSON 键名" in prompt
    assert "禁止 Markdown" in prompt
    assert "每个课程章节至少对应一张幻灯片" in prompt
    assert "允许一个章节对应多张幻灯片" in prompt
    assert "lesson_section_without_slide" in prompt
    assert "slide_section_unknown" in prompt


async def test_teacher_prompt_requires_word_and_ppt_quality_contract() -> None:
    provider = FakeChatProvider([__import__("json").dumps(teacher_payload())])

    await generate_teacher_content_with_llm({"topic": "牛顿定律"}, provider)

    prompt = "\n".join(message["content"] for message in provider.calls[0])
    assert "Word 教案" in prompt
    assert "每页只表达一个核心观点" in prompt
    assert "每页 1 至 5 个要点" in prompt
    assert "讲者备注" in prompt


async def test_teacher_generator_retries_schema_valid_english_content() -> None:
    english = teacher_payload()
    english["title"] = "Newton lesson"
    english["objectives"] = ["Explain force and acceleration"]
    english["lesson"] = {
        "sections": [
            {
                "heading": "Direct instruction",
                "body": "Connect force, mass, and acceleration.",
                "objectives": ["Explain force and acceleration"],
                "citations": ["course-1"],
            }
        ]
    }
    provider = FakeChatProvider(
        [
            __import__("json").dumps(english),
            __import__("json").dumps(teacher_payload(), ensure_ascii=False),
        ]
    )

    result = await generate_teacher_content_with_llm({"topic": "牛顿定律"}, provider)

    assert result.title == "牛顿第二定律课程"
    assert len(provider.calls) == 2
