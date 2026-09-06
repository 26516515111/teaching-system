"""题目生成、版本持久化和学生作答准备的公共接口。"""

from __future__ import annotations

import re
from collections.abc import Awaitable
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExerciseDraft(BaseModel):
    """工作流生成或加载的一道严格题目，不携带数据库实现细节。"""

    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    exercise_type: Literal["objective", "subjective"]
    prompt: str = Field(min_length=1, max_length=20_000)
    options: list[str] | None = None
    standard_answer: str | None = Field(default=None, max_length=20_000)
    rubric: dict[str, object] | None = None
    knowledge_point: str = Field(min_length=1, max_length=200)
    max_score: Decimal = Field(gt=0)
    bloom_level: (
        Literal["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
        | None
    ) = None
    evidence_ids: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="before")
    @classmethod
    def normalize_objective_answer(cls, value: object) -> object:
        """Accept letter answers when options contain the corresponding full text."""
        if not isinstance(value, dict) or value.get("exercise_type") != "objective":
            return value
        options = value.get("options")
        answer = value.get("standard_answer")
        if not isinstance(options, list) or not isinstance(answer, str):
            return value
        match = re.fullmatch(
            r"(?:选项\s*)?([A-Za-z])(?:[.、:：)]|\s|$)", answer.strip()
        )
        if not match:
            return value
        index = ord(match.group(1).upper()) - ord("A")
        if 0 <= index < len(options) and isinstance(options[index], str):
            normalized = dict(value)
            normalized["standard_answer"] = options[index]
            return normalized
        return value

    @model_validator(mode="after")
    def validate_scoring_contract(self) -> "ExerciseDraft":
        # 客观题必须给出可判分的选项和标准答案；主观题必须给出 rubric。
        if self.exercise_type == "objective":
            if not self.options or self.standard_answer not in self.options:
                raise ValueError("invalid_objective_exercise")
        elif not self.rubric:
            raise ValueError("subjective_rubric_required")
        return self


class PersistedExerciseSet(BaseModel):
    """持久化 adapter 返回给图的稳定版本与题目快照。"""

    model_config = ConfigDict(extra="forbid")

    version_id: UUID
    questions: list[ExerciseDraft] = Field(min_length=1, max_length=100)


class ExerciseSetStore(Protocol):
    """隐藏题目版本、Exercise 行和教师作业克隆的事务细节。"""

    async def prepare_homework_attempt(
        self, *, task_id: UUID, homework_id: UUID, course_id: UUID
    ) -> PersistedExerciseSet | None: ...

    async def persist_generated_set(
        self,
        *,
        task_id: UUID,
        course_id: UUID,
        questions: list[ExerciseDraft],
    ) -> PersistedExerciseSet: ...


class CourseContextLoader(Protocol):
    """课程资料检索能力的命名参数契约。"""

    def __call__(
        self,
        *,
        course_id: UUID,
        material_ids: list[UUID],
        knowledge_point_ids: list[UUID],
    ) -> Awaitable[list[dict[str, str]]]: ...


class QuestionGenerator(Protocol):
    """题目 Provider 的命名参数契约。"""

    def __call__(
        self,
        *,
        context_chunks: list[dict[str, object]],
        question_types: list[str],
        difficulty: str,
        question_count: int,
        memory_context: str,
    ) -> Awaitable[list[ExerciseDraft]]: ...
