"""Strict, checkpoint-serializable boundaries for versioned role content."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from teaching_learning.approvals.models import ContentType


class StrictContentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")


class ContentSection(StrictContentModel):
    heading: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=100_000)


class StudentReviewContent(StrictContentModel):
    audience: Literal["student"]
    title: str = Field(min_length=1, max_length=200)
    sections: list[ContentSection] = Field(min_length=1, max_length=50)


class TeacherMaterialContent(StrictContentModel):
    audience: Literal["teacher"]
    title: str = Field(min_length=1, max_length=200)
    sections: list[ContentSection] = Field(min_length=1, max_length=50)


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
