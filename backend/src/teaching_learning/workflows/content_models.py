"""Strict, checkpoint-serializable boundaries for versioned role content."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft


class StrictContentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")


ShortText = Annotated[str, Field(min_length=1, max_length=500)]
CitationId = Annotated[str, Field(min_length=1, max_length=100)]
BulletText = Annotated[str, Field(min_length=1, max_length=2000)]

LESSON_BODY_LIMIT = 20_000
BULLET_TEXT_LIMIT = 2_000
MAX_SLIDE_BULLETS = 20
SPEAKER_NOTES_LIMIT = 10_000


def _stable_truncate(text: str, limit: int, *, source_length: int | None = None) -> str:
    if len(text) <= limit:
        return text
    marker = f"[truncated: source_length={source_length or len(text)}]"
    prefix_length = limit - len(marker) - 1
    return f"{text[:prefix_length]}\n{marker}"


def prepare_teacher_section_text(body: str) -> tuple[str, list[str], str]:
    """Fit one source section into bounded lesson, slide, and notes fields."""

    lesson_body = _stable_truncate(body, LESSON_BODY_LIMIT)
    bullet_capacity = BULLET_TEXT_LIMIT * MAX_SLIDE_BULLETS
    if len(body) <= bullet_capacity:
        bullets = [
            body[start : start + BULLET_TEXT_LIMIT]
            for start in range(0, len(body), BULLET_TEXT_LIMIT)
        ]
    else:
        prefix_count = MAX_SLIDE_BULLETS - 1
        prefix_length = BULLET_TEXT_LIMIT * prefix_count
        bullets = [
            body[start : start + BULLET_TEXT_LIMIT]
            for start in range(0, prefix_length, BULLET_TEXT_LIMIT)
        ]
        bullets.append(
            _stable_truncate(
                body[prefix_length:],
                BULLET_TEXT_LIMIT,
                source_length=len(body),
            )
        )
    speaker_notes = _stable_truncate(body, SPEAKER_NOTES_LIMIT)
    return lesson_body, bullets, speaker_notes


class ContentSection(StrictContentModel):
    heading: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=100_000)


class StudentReviewContent(StrictContentModel):
    audience: Literal["student"]
    title: str = Field(min_length=1, max_length=200)
    sections: list[ContentSection] = Field(min_length=1, max_length=50)


class CitationRef(StrictContentModel):
    id: CitationId
    source: str = Field(min_length=1, max_length=500)
    locator: str = Field(min_length=1, max_length=500)


class LessonSection(StrictContentModel):
    heading: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    objectives: list[ShortText] = Field(min_length=0, max_length=20)
    citations: list[CitationId] = Field(min_length=0, max_length=20)


class LessonPlan(StrictContentModel):
    sections: list[LessonSection] = Field(min_length=1, max_length=50)


class Slide(StrictContentModel):
    title: str = Field(min_length=1, max_length=200)
    bullets: list[BulletText] = Field(min_length=1, max_length=20)
    speaker_notes: str = Field(min_length=1, max_length=10_000)
    lesson_section: str = Field(min_length=1, max_length=200)
    citations: list[CitationId] = Field(min_length=0, max_length=20)


class TeacherMaterialContent(StrictContentModel):
    audience: Literal["teacher"]
    title: str = Field(min_length=1, max_length=200)
    objectives: list[ShortText] = Field(min_length=1, max_length=20)
    lesson: LessonPlan
    slides: list[Slide] = Field(min_length=1, max_length=100)
    citations: list[CitationRef] = Field(min_length=1, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def upgrade_legacy_sections(cls, value: object) -> object:
        """Accept Task 9 teacher sections while emitting only the unified shape."""

        if not isinstance(value, dict) or "sections" not in value:
            return value
        upgraded = dict(value)
        raw_sections = upgraded.pop("sections")
        if not isinstance(raw_sections, list) or not raw_sections:
            return upgraded
        objective = "Review the teaching material"
        citation_id = "legacy-material"
        normalized_sections = [
            section.model_dump() if isinstance(section, ContentSection) else section
            for section in raw_sections
        ]
        prepared_sections: list[tuple[str, tuple[str, list[str], str]]] = []
        for section in normalized_sections:
            if not isinstance(section, dict):
                continue
            heading = section.get("heading")
            body = section.get("body")
            if isinstance(heading, str) and isinstance(body, str):
                prepared_sections.append((heading, prepare_teacher_section_text(body)))
        lesson_sections = [
            {
                "heading": heading,
                "body": prepared_text[0],
                "objectives": [objective],
                "citations": [citation_id],
            }
            for heading, prepared_text in prepared_sections
        ]
        upgraded.update(
            objectives=[objective],
            lesson={"sections": lesson_sections},
            slides=[
                {
                    "title": heading,
                    "bullets": prepared_text[1],
                    "speaker_notes": prepared_text[2],
                    "lesson_section": heading,
                    "citations": [citation_id],
                }
                for heading, prepared_text in prepared_sections
            ],
            citations=[
                {
                    "id": citation_id,
                    "source": "Legacy teacher material",
                    "locator": "Task 9 sections",
                }
            ],
        )
        return upgraded

    @model_validator(mode="after")
    def reject_ambiguous_citations(self) -> "TeacherMaterialContent":
        citation_ids = [citation.id for citation in self.citations]
        if len(citation_ids) != len(set(citation_ids)):
            raise ValueError("duplicate_citation_id")
        reference_lists = [
            *(section.citations for section in self.lesson.sections),
            *(slide.citations for slide in self.slides),
        ]
        if any(len(items) != len(set(items)) for items in reference_lists):
            raise ValueError("duplicate_citation_reference")
        return self


class ExerciseSetContent(StrictContentModel):
    """可评分题目版本；Exercise 行是查询模型，本内容是不可变审计快照。"""

    audience: Literal["exercise"]
    title: str = Field(min_length=1, max_length=200)
    questions: list[ExerciseDraft] = Field(min_length=1, max_length=100)


RoleContent = Annotated[
    StudentReviewContent | TeacherMaterialContent | ExerciseSetContent,
    Field(discriminator="audience"),
]


class VersionedContent(StrictContentModel):
    """Unified storage envelope without any Task 10/11 generation behavior."""

    # 版本信封统一承载学生复习或教师材料，content_type 必须和 audience 一致，
    # 这样持久化层不需要猜测当前版本属于哪种工作流。
    content_type: ContentType
    content: RoleContent

    @model_validator(mode="after")
    def content_type_matches_audience(self) -> "VersionedContent":
        expected = {
            ContentType.STUDENT_REVIEW: "student",
            ContentType.TEACHER_MATERIAL: "teacher",
            ContentType.EXERCISE_SET: "exercise",
        }[self.content_type]
        if self.content.audience != expected:
            raise ValueError("content_type_audience_mismatch")
        return self
