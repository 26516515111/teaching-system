"""Checkpoint-safe state for teacher preparation."""

from typing import TypedDict

from pydantic import JsonValue


class TeacherPreparationState(TypedDict, total=False):
    task_id: str
    topic: str
    source_sections: list[dict[str, str]]
    status: str
    version_id: str
    approved_version_id: str | None
    draft_content: dict[str, JsonValue]
    approved_content: dict[str, JsonValue]
    quality_attempts: int
    revision_count: int
    rejection_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool
