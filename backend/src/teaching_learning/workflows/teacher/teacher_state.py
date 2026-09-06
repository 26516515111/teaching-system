"""Teacher parent state and supported teacher workflow modes."""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

from pydantic import JsonValue

TeacherMode = Literal["lesson_plan", "teacher_exercise"]


class TeacherParentState(TypedDict, total=False):
    """教师父图 checkpoint 状态：输入身份/任务，输出备课或出题结果。"""

    # mode 决定下一跳；版本、质量反馈和恢复事件字段会跨 checkpoint 持久化。
    role: Literal["teacher"]
    task_type: str
    mode: TeacherMode
    authenticated_profile: dict[str, JsonValue]
    task_input: dict[str, JsonValue]
    branch_id: str
    user_memory_context: dict[str, JsonValue]
    retrieved_guidance: list[dict[str, JsonValue]]
    retrieved_episode_context: list[dict[str, JsonValue]]
    memory_snapshot_meta: dict[str, JsonValue]
    visited_nodes: Annotated[list[str], operator.add]
    final_output: dict[str, JsonValue]
    task_id: str
    thread_id: str
    course_id: str
    actor_id: str
    learning_goal: str
    topic: str
    source_sections: list[dict[str, str]]
    course_chunks: list[JsonValue]
    current_information_required: bool
    outline: JsonValue
    gaps: list[JsonValue]
    understanding_attempts: int
    status: str
    version_id: str
    approved_version_id: str | None
    needs_web_research: bool
    search_enabled: bool
    search_query: str
    search_questions: list[JsonValue]
    web_sources: list[JsonValue]
    search_attempts: int
    research_status: str
    quality_attempts: int
    quality_issues: list[str]
    attention_summary: str | None
    draft_content: dict[str, JsonValue]
    approved_content: dict[str, JsonValue]
    revision_count: int
    rejection_feedback: str | None
    manual_review_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool
    source_type: str
    image_uri: str | None
    image_name: str | None
    image_mime_type: str | None
    question_text: str | None
    teacher_answer: str | None
    material_ids: list[str]
    plan_prompt: str
    knowledge_scope: dict[str, JsonValue]
    generation_options: dict[str, JsonValue]
    session_seed: dict[str, JsonValue]
    selected_document_ids: list[str]
    question_types: list[str]
    difficulty: str
    question_count: int
    retrieved_chunks: list[JsonValue]
    questions: list[JsonValue]
    student_delivery_mode: str
    waiting_reason: str
