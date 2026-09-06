"""Validated assessment inputs, scoring evidence, and API responses."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RubricEvidence(BaseModel):
    """A traceable excerpt supporting one rubric criterion score."""

    model_config = ConfigDict(extra="forbid")

    reference: str = Field(min_length=1, max_length=200, pattern=r"^answer:\d+-\d+$")
    quote: str = Field(min_length=1, max_length=2000)

    @field_validator("reference", "quote")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("evidence text must not be blank")
        return value


class CriterionScore(BaseModel):
    """A bounded score with rationale and evidence for one named criterion."""

    model_config = ConfigDict(extra="forbid")

    criterion: str = Field(min_length=1, max_length=100)
    score: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    max_score: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    reason: str = Field(min_length=1, max_length=2000)
    evidence: list[RubricEvidence] = Field(min_length=1, max_length=20)

    @field_validator("criterion", "reason")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("rubric text must not be blank")
        return value

    @model_validator(mode="after")
    def score_does_not_exceed_maximum(self) -> "CriterionScore":
        if self.score > self.max_score:
            raise ValueError("criterion score exceeds maximum")
        return self


class RubricScore(BaseModel):
    """Strict provider result; domain validation binds it to an exercise rubric."""

    model_config = ConfigDict(extra="forbid")

    criteria: list[CriterionScore] = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=1, max_length=4000)

    @field_validator("reason")
    @classmethod
    def reject_blank_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("rubric reason must not be blank")
        return value


class AttemptAnswerRequest(BaseModel):
    """An unscored client answer; score and evidence fields are forbidden."""

    model_config = ConfigDict(extra="forbid")

    exercise_id: UUID
    answer: str = Field(min_length=1, max_length=10_000)

    @field_validator("answer")
    @classmethod
    def reject_blank_answer(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("answer must not be blank")
        return value


class AttemptSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[AttemptAnswerRequest] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def exercise_ids_are_unique(self) -> "AttemptSubmitRequest":
        exercise_ids = [answer.exercise_id for answer in self.answers]
        if len(exercise_ids) != len(set(exercise_ids)):
            raise ValueError("duplicate exercise ids")
        return self


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    student_id: UUID
    round_number: int
    submitted_at: datetime
    total_score: Decimal
    total_possible: Decimal
    error_rate: Decimal
    answer_reviews: list["AnswerReview"] = Field(default_factory=list)


class AnswerReview(BaseModel):
    """Post-submission per-question result; never returned before an attempt."""

    exercise_id: UUID
    answer: str
    score: Decimal
    possible: Decimal
    correct: bool
    reference_answer: str | None
    reason: str
