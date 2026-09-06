"""Pure routing and injectable persistence nodes for student review."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Literal, Protocol
from uuid import UUID

from langgraph.types import interrupt
from pydantic import JsonValue, ValidationError

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.content_models import (
    ContentSection,
    StudentReviewContent,
)
from teaching_learning.workflows.legacy.student_state import (
    ApprovalDecisionEnvelope,
    AttemptScoredEnvelope,
    StudentReviewState,
)


class StudentReviewPersistence(Protocol):
    """Task 10 port; the SQLAlchemy adapter is intentionally deferred."""

    async def create_version(
        self,
        *,
        task_id: UUID,
        parent_version_id: UUID | None,
        content_type: ContentType,
        content: StudentReviewContent,
        evidence: dict[str, JsonValue] | None,
        rejection_feedback: str | None,
    ) -> UUID: ...


StudentContentGenerator = Callable[
    [StudentReviewState], Awaitable[StudentReviewContent]
]


async def generate_student_content(state: StudentReviewState) -> StudentReviewContent:
    """Create deterministic structured review content from checkpoint data."""

    sections = [
        ContentSection.model_validate(item) for item in state["source_sections"]
    ]
    evidence = state.get("scoring_evidence")
    if evidence is not None:
        sections.append(
            ContentSection(
                heading="Remediation evidence",
                body=json.dumps(evidence, ensure_ascii=False, sort_keys=True),
            )
        )
    feedback = state.get("rejection_feedback")
    if feedback:
        sections.append(ContentSection(heading="Revision feedback", body=feedback))
    return StudentReviewContent(
        audience="student", title=state["learning_goal"], sections=sections
    )


def make_generate_node(
    persistence: StudentReviewPersistence,
    generator: StudentContentGenerator,
) -> Callable[[StudentReviewState], Awaitable[StudentReviewState]]:
    async def generate(state: StudentReviewState) -> StudentReviewState:
        # 从 LangGraph 角度看，内容生成和版本持久化属于同一个节点：
        # 恢复执行前必须先把新版本写入状态和数据库，才能再次等待事件。
        parent = state.get("version_id")
        content = await generator(state)
        version_id = await persistence.create_version(
            task_id=UUID(state["task_id"]),
            parent_version_id=UUID(parent) if parent is not None else None,
            content_type=ContentType.STUDENT_REVIEW,
            content=content,
            evidence=state.get("scoring_evidence"),
            rejection_feedback=state.get("rejection_feedback"),
        )
        return {
            "status": "waiting_answer",
            "version_id": str(version_id),
            "approved_version_id": None,
            "remediation_round": state.get("remediation_round", 0),
            "revision_count": state.get("revision_count", 0),
            "high_error_threshold": state.get("high_error_threshold", 0.4),
            "processed_event_ids": state.get("processed_event_ids", []),
            "resume_valid": False,
        }

    return generate


def _matches_waiting_state(
    state: StudentReviewState, event_id: UUID, task_id: UUID, version_id: UUID
) -> bool:
    return (
        str(event_id) not in state.get("processed_event_ids", [])
        and str(task_id) == state.get("task_id")
        and str(version_id) == state.get("version_id")
    )


def await_answer(state: StudentReviewState) -> StudentReviewState:
    # interrupt() 会保存 checkpoint 并把控制权交给 API；
    # 后续 outbox 恢复时，必须提供对应当前版本的 AttemptScoredEnvelope。
    raw = interrupt(
        {
            "kind": "answer_required",
            "task_id": state["task_id"],
            "version_id": state["version_id"],
        }
    )
    try:
        event = AttemptScoredEnvelope.model_validate(raw)
    except (TypeError, ValueError, ValidationError):
        return {"resume_valid": False, "status": "waiting_answer"}
    if not _matches_waiting_state(
        state, event.event_id, event.task_id, event.version_id
    ):
        return {"resume_valid": False, "status": "waiting_answer"}
    processed = [*state.get("processed_event_ids", []), str(event.event_id)]
    update: StudentReviewState = {
        "resume_valid": True,
        "processed_event_ids": processed,
        "error_rate": event.error_rate,
        "scoring_evidence": event.evidence,
    }
    threshold = state.get("high_error_threshold", 0.4)
    rounds = state.get("remediation_round", 0)
    if event.error_rate < threshold:
        update["status"] = "waiting_approval"
    elif rounds < 2:
        update["status"] = "generating"
        update["remediation_round"] = rounds + 1
    else:
        update["status"] = "needs_attention"
    return update


def route_after_scoring(
    state: StudentReviewState,
) -> Literal["generate", "approval", "needs_attention"]:
    if state["error_rate"] < state.get("high_error_threshold", 0.4):
        return "approval"
    if state.get("remediation_round", 0) < 2:
        return "generate"
    return "needs_attention"


def route_after_answer(
    state: StudentReviewState,
) -> Literal["answer", "generate", "approval", "needs_attention"]:
    if not state.get("resume_valid", False):
        return "answer"
    status = state.get("status")
    if status == "generating":
        return "generate"
    if status == "waiting_approval":
        return "approval"
    return "needs_attention"


def await_approval(state: StudentReviewState) -> StudentReviewState:
    # 审批和答题评分使用相同的持久化 interrupt 模式；
    # 审批拒绝的反馈会在限定次数内回流到 generate()。
    raw = interrupt(
        {
            "kind": "approval_required",
            "task_id": state["task_id"],
            "version_id": state["version_id"],
        }
    )
    try:
        event = ApprovalDecisionEnvelope.model_validate(raw)
    except (TypeError, ValueError, ValidationError):
        return {"resume_valid": False, "status": "waiting_approval"}
    if not _matches_waiting_state(
        state, event.event_id, event.task_id, event.version_id
    ):
        return {"resume_valid": False, "status": "waiting_approval"}
    processed = [*state.get("processed_event_ids", []), str(event.event_id)]
    if event.decision == "approved":
        return {
            "resume_valid": True,
            "processed_event_ids": processed,
            "status": "approved",
            "approved_version_id": state["version_id"],
        }
    revisions = state.get("revision_count", 0)
    if revisions < 2:
        return {
            "resume_valid": True,
            "processed_event_ids": processed,
            "status": "generating",
            "revision_count": revisions + 1,
            "rejection_feedback": event.feedback,
        }
    return {
        "resume_valid": True,
        "processed_event_ids": processed,
        "status": "needs_attention",
        "rejection_feedback": event.feedback,
    }


def route_after_approval(
    state: StudentReviewState,
) -> Literal["approval", "generate", "approved", "needs_attention"]:
    if not state.get("resume_valid", False):
        return "approval"
    if state.get("status") == "approved":
        return "approved"
    if state.get("status") == "needs_attention":
        return "needs_attention"
    return "generate"


def finish_attention(state: StudentReviewState) -> StudentReviewState:
    return {"status": "needs_attention"}
