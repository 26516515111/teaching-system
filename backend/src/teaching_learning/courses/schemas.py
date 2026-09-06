"""Course and membership API schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from teaching_learning.courses.models import MembershipStatus
from teaching_learning.identity.models import UserRole


class CourseCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    subject: str = Field(min_length=1, max_length=100)
    grade: str = Field(min_length=1, max_length=100)

    @field_validator("name", "subject", "grade")
    @classmethod
    def strip_non_empty_fields(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("course fields cannot be blank")
        return stripped


class CourseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    teacher_id: UUID
    name: str
    subject: str
    grade: str


class CourseCreatedResponse(CourseResponse):
    invite_code: str


class JoinCourseRequest(BaseModel):
    invite_code: str = Field(min_length=16, max_length=200)


class MembershipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    student_id: UUID
    status: MembershipStatus


class InviteResponse(BaseModel):
    invite_code: str


class CourseMemberResponse(BaseModel):
    id: UUID
    username: str
    display_name: str
    role: UserRole
    joined_at: datetime


class CourseKnowledgePointAnalytics(BaseModel):
    knowledge_point: str
    mastery_rate: float


class CourseStudentAnalytics(BaseModel):
    student_id: UUID
    display_name: str
    average_score_rate: float
    error_rate: float
    weaknesses: list[str]
    last_submitted_at: datetime | None


class CoursePublishedExerciseAnalytics(BaseModel):
    exercise_id: UUID
    prompt: str
    standard_answer: str | None
    correct_rate: float
    response_count: int


class CourseAnalyticsResponse(BaseModel):
    average_score_rate: float
    completion_rate: float
    knowledge_points: list[CourseKnowledgePointAnalytics]
    students: list[CourseStudentAnalytics]
    published_exercises: list[CoursePublishedExerciseAnalytics]
