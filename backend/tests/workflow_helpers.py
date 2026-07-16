"""Workflow test helpers."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import JsonValue

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.content_models import StudentReviewContent


@dataclass(frozen=True)
class SavedStudentVersion:
    id: UUID
    task_id: UUID
    parent_version_id: UUID | None
    content_type: ContentType
    content: StudentReviewContent
    evidence: dict[str, JsonValue] | None
    rejection_feedback: str | None


class FakeStudentReviewPersistence:
    """In-memory Task 10 persistence port with observable version lineage."""

    def __init__(self) -> None:
        self.versions: list[SavedStudentVersion] = []

    async def create_version(
        self,
        *,
        task_id: UUID,
        parent_version_id: UUID | None,
        content_type: ContentType,
        content: StudentReviewContent,
        evidence: dict[str, JsonValue] | None,
        rejection_feedback: str | None,
    ) -> UUID:
        version_id = uuid4()
        self.versions.append(
            SavedStudentVersion(
                id=version_id,
                task_id=task_id,
                parent_version_id=parent_version_id,
                content_type=content_type,
                content=content,
                evidence=evidence,
                rejection_feedback=rejection_feedback,
            )
        )
        return version_id
