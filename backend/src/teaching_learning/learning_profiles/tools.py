from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from teaching_learning.learning_profiles.schemas import StudentLearningProfileQuery
from teaching_learning.learning_profiles.service import read_student_learning_profile


def make_student_learning_profile_tool(
    session_factory: Callable[[], Any], *, actor_id: UUID, course_id: UUID
):
    async def student_learning_profile_tool(
        query: StudentLearningProfileQuery | dict[str, Any] | None = None,
    ):
        parsed = StudentLearningProfileQuery.model_validate(query or {})
        async with session_factory() as session:
            return await read_student_learning_profile(
                session,
                actor_id=actor_id,
                course_id=course_id,
                knowledge_points=parsed.knowledge_points,
            )

    return student_learning_profile_tool
