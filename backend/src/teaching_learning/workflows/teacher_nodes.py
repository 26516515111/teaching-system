"""Pure quality checks and injectable teacher preparation nodes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, Protocol
from uuid import UUID

from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, ValidationError

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.content_models import (
    CitationRef,
    LessonPlan,
    LessonSection,
    Slide,
    TeacherMaterialContent,
    prepare_teacher_section_text,
)
from teaching_learning.workflows.student_state import ApprovalDecisionEnvelope
from teaching_learning.workflows.teacher_state import TeacherPreparationState


class QualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objectives_covered: bool
    citations_resolve: bool
    lesson_slide_consistent: bool

    @property
    def passed(self) -> bool:
        return (
            self.objectives_covered
            and self.citations_resolve
            and self.lesson_slide_consistent
        )


class TeacherMaterialPersistence(Protocol):
    """Task 11 port; the SQLAlchemy adapter is intentionally deferred."""

    async def create_version(
        self,
        *,
        task_id: UUID,
        parent_version_id: UUID | None,
        content_type: ContentType,
        content: TeacherMaterialContent,
        rejection_feedback: str | None,
    ) -> UUID: ...


TeacherContentGenerator = Callable[
    [TeacherPreparationState], Awaitable[TeacherMaterialContent]
]


def quality_check(content: TeacherMaterialContent) -> QualityReport:
    """Validate objective, citation, and lesson/slide relationships without mutation."""

    covered = {
        objective
        for section in content.lesson.sections
        for objective in section.objectives
    }
    citation_ids = {citation.id for citation in content.citations}
    referenced = {
        citation
        for section in content.lesson.sections
        for citation in section.citations
    } | {citation for slide in content.slides for citation in slide.citations}
    lesson_headings = [section.heading for section in content.lesson.sections]
    slide_headings = [slide.lesson_section for slide in content.slides]
    return QualityReport(
        objectives_covered=set(content.objectives) <= covered,
        citations_resolve=bool(referenced) and referenced <= citation_ids,
        lesson_slide_consistent=(
            slide_headings == lesson_headings
            and all(slide.speaker_notes.strip() for slide in content.slides)
        ),
    )


async def generate_teacher_content(
    state: TeacherPreparationState,
) -> TeacherMaterialContent:
    """Create deterministic unified teacher material from checkpoint data."""

    objective = f"Explain {state['topic']}"
    citation_id = "course-material"
    prepared_sections = [
        (item["heading"], prepare_teacher_section_text(item["body"]))
        for item in state["source_sections"]
    ]
    feedback = state.get("rejection_feedback")
    if feedback:
        prepared_sections.append(
            ("Requested revision", prepare_teacher_section_text(feedback))
        )
    sections = [
        LessonSection(
            heading=heading,
            body=prepared_text[0],
            objectives=[objective],
            citations=[citation_id],
        )
        for heading, prepared_text in prepared_sections
    ]
    return TeacherMaterialContent(
        audience="teacher",
        title=state["topic"],
        objectives=[objective],
        lesson=LessonPlan(sections=sections),
        slides=[
            Slide(
                title=heading,
                bullets=prepared_text[1],
                speaker_notes=prepared_text[2],
                lesson_section=heading,
                citations=[citation_id],
            )
            for heading, prepared_text in prepared_sections
        ],
        citations=[
            CitationRef(
                id=citation_id,
                source="Course material",
                locator="Provided source sections",
            )
        ],
    )


def make_generate_node(
    generator: TeacherContentGenerator,
) -> Callable[[TeacherPreparationState], Awaitable[TeacherPreparationState]]:
    async def generate(state: TeacherPreparationState) -> TeacherPreparationState:
        content = await generator(state)
        return {
            "status": "quality_check",
            "draft_content": TeacherMaterialContent.model_validate(content).model_dump(
                mode="json"
            ),
            "quality_attempts": state.get("quality_attempts", 0) + 1,
            "processed_event_ids": state.get("processed_event_ids", []),
            "revision_count": state.get("revision_count", 0),
            "resume_valid": False,
        }

    return generate


def inspect_quality(state: TeacherPreparationState) -> TeacherPreparationState:
    report = quality_check(
        TeacherMaterialContent.model_validate(state["draft_content"])
    )
    if report.passed:
        return {"status": "quality_passed"}
    if state.get("quality_attempts", 0) < 2:
        return {"status": "generating"}
    return {"status": "needs_attention"}


def route_after_quality(
    state: TeacherPreparationState,
) -> Literal["generate", "persist", "needs_attention"]:
    if state["status"] == "quality_passed":
        return "persist"
    if state["status"] == "generating":
        return "generate"
    return "needs_attention"


def make_persist_node(
    persistence: TeacherMaterialPersistence,
) -> Callable[[TeacherPreparationState], Awaitable[TeacherPreparationState]]:
    async def persist(state: TeacherPreparationState) -> TeacherPreparationState:
        parent = state.get("version_id")
        version_id = await persistence.create_version(
            task_id=UUID(state["task_id"]),
            parent_version_id=UUID(parent) if parent is not None else None,
            content_type=ContentType.TEACHER_MATERIAL,
            content=TeacherMaterialContent.model_validate(state["draft_content"]),
            rejection_feedback=state.get("rejection_feedback"),
        )
        return {
            "status": "waiting_approval",
            "version_id": str(version_id),
            "approved_version_id": None,
            "resume_valid": False,
        }

    return persist


def _matches_waiting_state(
    state: TeacherPreparationState, event: ApprovalDecisionEnvelope
) -> bool:
    return (
        str(event.event_id) not in state.get("processed_event_ids", [])
        and str(event.task_id) == state.get("task_id")
        and str(event.version_id) == state.get("version_id")
    )


def await_approval(state: TeacherPreparationState) -> TeacherPreparationState:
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
    if not _matches_waiting_state(state, event):
        return {"resume_valid": False, "status": "waiting_approval"}
    processed = [*state.get("processed_event_ids", []), str(event.event_id)]
    if event.decision == "approved":
        return {
            "resume_valid": True,
            "processed_event_ids": processed,
            "status": "approved",
            "approved_version_id": state["version_id"],
            "approved_content": state["draft_content"],
        }
    revisions = state.get("revision_count", 0)
    if revisions < 2:
        return {
            "resume_valid": True,
            "processed_event_ids": processed,
            "status": "generating",
            "revision_count": revisions + 1,
            "rejection_feedback": event.feedback,
            "quality_attempts": 0,
        }
    return {
        "resume_valid": True,
        "processed_event_ids": processed,
        "status": "needs_attention",
        "rejection_feedback": event.feedback,
    }


def route_after_approval(
    state: TeacherPreparationState,
) -> Literal["approval", "generate", "approved", "needs_attention"]:
    if not state.get("resume_valid", False):
        return "approval"
    if state["status"] == "approved":
        return "approved"
    if state["status"] == "needs_attention":
        return "needs_attention"
    return "generate"


def finish_attention(state: TeacherPreparationState) -> TeacherPreparationState:
    return {"status": "needs_attention"}
