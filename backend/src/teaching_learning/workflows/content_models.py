"""Strict, checkpoint-serializable boundaries for versioned role content."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from teaching_learning.approvals.models import ContentType


class StrictContentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")


ShortText = Annotated[str, Field(min_length=1, max_length=500)]
CitationId = Annotated[str, Field(min_length=1, max_length=100)]
BulletText = Annotated[str, Field(min_length=1, max_length=2000)]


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
        lesson_sections = [
            {
                "heading": section.get("heading"),
                "body": section.get("body"),
                "objectives": [objective],
                "citations": [citation_id],
            }
            for section in normalized_sections
            if isinstance(section, dict)
        ]
        upgraded.update(
            objectives=[objective],
            lesson={"sections": lesson_sections},
            slides=[
                {
                    "title": section["heading"],
                    "bullets": [section["body"]],
                    "speaker_notes": section["body"],
                    "lesson_section": section["heading"],
                    "citations": [citation_id],
                }
                for section in lesson_sections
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


RoleContent = Annotated[
    StudentReviewContent | TeacherMaterialContent, Field(discriminator="audience")
]


class VersionedContent(StrictContentModel):
    """Unified storage envelope without any Task 10/11 generation behavior."""

    content_type: ContentType
    content: RoleContent

    @model_validator(mode="after")
    def content_type_matches_audience(self) -> "VersionedContent":
        expected = {
            ContentType.STUDENT_REVIEW: "student",
            ContentType.TEACHER_MATERIAL: "teacher",
        }[self.content_type]
        if self.content.audience != expected:
            raise ValueError("content_type_audience_mismatch")
        return self
