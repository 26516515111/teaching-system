"""The only namespace builder used by the Memory module."""

from dataclasses import dataclass
from uuid import UUID

from teaching_learning.memory.scope import MemoryScope

ALLOWED_TASK_TYPES = frozenset(
    {
        "student_review",
        "teacher_prep",
        "lesson_plan",
        "teacher_exercise",
        "review_material",
        "teacher_homework",
        "self_exercise",
    }
)


def _validate_task_type(task_type: str) -> None:
    if task_type not in ALLOWED_TASK_TYPES:
        raise ValueError("invalid_memory_task_type")


@dataclass(frozen=True)
class MemoryNamespace:
    """Build validated, server-scoped Store namespaces."""

    def episodes(self, *, scope: MemoryScope, task_type: str) -> tuple[str, ...]:
        _validate_task_type(task_type)
        return (
            "memory",
            "episodic",
            "episodes",
            str(scope.tenant_id),
            str(scope.user_id),
            task_type,
        )

    def user_profile(self, *, scope: MemoryScope) -> tuple[str, ...]:
        return (
            "memory",
            "semantic",
            "user_profile",
            str(scope.tenant_id),
            str(scope.user_id),
        )

    def agent_guidance(self, *, tenant_id: UUID, task_type: str) -> tuple[str, ...]:
        _validate_task_type(task_type)
        return ("memory", "semantic", "agent_guidance", str(tenant_id), task_type)

    def critiques(self, *, scope: MemoryScope, task_id: UUID) -> tuple[str, ...]:
        return (
            "memory",
            "episodic",
            "critiques",
            str(scope.tenant_id),
            str(scope.user_id),
            str(task_id),
        )
