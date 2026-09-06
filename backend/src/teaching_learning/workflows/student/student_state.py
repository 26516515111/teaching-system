"""Student parent state and supported student workflow modes."""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

from pydantic import JsonValue

StudentMode = Literal["review_material", "teacher_homework", "self_exercise"]


class StudentParentState(TypedDict, total=False):
    """学生父图 checkpoint 状态：输入身份/任务，输出能力结果和最终公开投影。"""

    # mode 决定下一跳；version_id 与 processed_event_ids 共同保护跨中断恢复的一致性。
    role: Literal["student"]
    task_type: str
    mode: StudentMode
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
    remediation_round: int
    revision_count: int
    high_error_threshold: float
    error_rate: float
    scoring_evidence: dict[str, JsonValue]
    rejection_feedback: str | None
    manual_review_feedback: str | None
    processed_event_ids: list[str]
    resume_valid: bool
    attention_summary: str | None
    material_ids: list[str]
    knowledge_point_ids: list[str]
    question_types: list[str]
    difficulty: str
    question_count: int
    guidance: list[str]
    context_chunks: list[JsonValue]
    evidence_snapshot: list[JsonValue]
    tool_audit: list[JsonValue]
    prompt_messages: list[dict[str, JsonValue]]
    generation_attempts: int
    error_code: str | None
    questions: list[JsonValue]
    answers: dict[str, str]
    homework_id: str
    available: bool
    selected_wrong_question_ids: list[str]
    wrong_question_ids: list[str]
