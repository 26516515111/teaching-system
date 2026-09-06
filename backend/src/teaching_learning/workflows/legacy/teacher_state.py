"""Checkpoint-safe state for teacher preparation."""

from typing import TypedDict

from pydantic import JsonValue


class TeacherPreparationState(TypedDict, total=False):
    # 教师图的状态按“生成 -> 质量 -> 持久化 -> 审批”阶段累积；
    # quality_* 和 revision_* 字段用于限制循环次数并解释失败原因。
    task_id: str
    thread_id: str
    actor_id: str
    topic: str
    source_sections: list[dict[str, str]]
    status: str
    version_id: str
    approved_version_id: str | None
    draft_content: dict[str, JsonValue]
    approved_content: dict[str, JsonValue]
    quality_attempts: int
    llm_invoked: bool
    quality_issues: list[str]
    quality_feedback: list[str]
    attention_summary: str | None
    revision_count: int
    rejection_feedback: str | None
    manual_review_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool
