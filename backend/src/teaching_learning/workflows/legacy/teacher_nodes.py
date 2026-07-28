"""Pure quality checks and injectable teacher preparation nodes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, Protocol
from uuid import UUID

from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, ValidationError

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.common.contracts.events import (
    ApprovalDecisionEnvelope,
)
from teaching_learning.workflows.content_models import (
    CitationRef,
    LessonPlan,
    LessonSection,
    Slide,
    TeacherMaterialContent,
    prepare_teacher_section_text,
)
from teaching_learning.workflows.legacy.teacher_state import TeacherPreparationState


class QualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objectives_covered: bool
    citations_resolve: bool
    lesson_slide_consistent: bool
    content_readable: bool
    issue_codes: list[str]
    summary: str

    @property
    def passed(self) -> bool:
        return (
            self.objectives_covered
            and self.citations_resolve
            and self.lesson_slide_consistent
            and self.content_readable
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


def _normalize_objective(value: str) -> str:
    return " ".join(value.split())


def quality_check(content: TeacherMaterialContent) -> QualityReport:
    """Validate objective, citation, and lesson/slide relationships without mutation."""

    covered = {
        _normalize_objective(objective)
        for section in content.lesson.sections
        for objective in section.objectives
        if _normalize_objective(objective)
    }
    global_objectives = [
        _normalize_objective(objective)
        for objective in content.objectives
        if _normalize_objective(objective)
    ]
    citation_ids = {citation.id for citation in content.citations}
    referenced = {
        citation
        for section in content.lesson.sections
        for citation in section.citations
    } | {citation for slide in content.slides for citation in slide.citations}
    lesson_headings = {section.heading.strip() for section in content.lesson.sections}
    slide_headings = {slide.lesson_section.strip() for slide in content.slides}
    objectives_covered = bool(global_objectives) and all(
        objective in covered for objective in global_objectives
    )
    citations_resolve = bool(referenced) and referenced <= citation_ids
    missing_slide_sections = lesson_headings - slide_headings
    unknown_slide_sections = slide_headings - lesson_headings
    notes_missing = any(not slide.speaker_notes.strip() for slide in content.slides)
    lesson_body_insufficient = any(
        len("".join(section.body.split())) < 20 for section in content.lesson.sections
    )
    slide_bullet_count_exceeded = any(
        len(slide.bullets) > 5 for slide in content.slides
    )
    slide_bullet_too_long = any(
        len(bullet) > 80 for slide in content.slides for bullet in slide.bullets
    )
    issue_codes: list[str] = []
    if not objectives_covered:
        issue_codes.append("objectives_not_covered")
    if not citations_resolve:
        issue_codes.append("citations_unresolved")
    if missing_slide_sections:
        issue_codes.append("lesson_section_without_slide")
    if unknown_slide_sections:
        issue_codes.append("slide_section_unknown")
    if notes_missing:
        issue_codes.append("slide_notes_missing")
    if lesson_body_insufficient:
        issue_codes.append("lesson_section_body_insufficient")
    if slide_bullet_count_exceeded:
        issue_codes.append("slide_bullet_count_exceeded")
    if slide_bullet_too_long:
        issue_codes.append("slide_bullet_too_long")
    issue_labels = {
        "objectives_not_covered": "课程目标未被各章节充分覆盖",
        "citations_unresolved": "存在缺失或无法解析的引用",
        "lesson_section_without_slide": "部分课程章节没有对应幻灯片",
        "slide_section_unknown": "部分幻灯片指向不存在的课程章节",
        "slide_notes_missing": "部分幻灯片缺少讲者备注",
        "lesson_section_body_insufficient": (
            "部分 Word 教案章节内容过短，无法支撑教学实施"
        ),
        "slide_bullet_count_exceeded": "部分 PPT 幻灯片要点超过 5 条，页面信息过密",
        "slide_bullet_too_long": "部分 PPT 要点超过 80 个字符，应拆分或移入讲者备注",
    }
    summary = (
        "草稿质量检查通过。"
        if not issue_codes
        else "草稿质量检查未通过："
        + "；".join(issue_labels[code] for code in issue_codes)
        + "。"
    )
    return QualityReport(
        objectives_covered=objectives_covered,
        citations_resolve=citations_resolve,
        lesson_slide_consistent=not (
            missing_slide_sections or unknown_slide_sections or notes_missing
        ),
        content_readable=not (
            lesson_body_insufficient
            or slide_bullet_count_exceeded
            or slide_bullet_too_long
        ),
        issue_codes=issue_codes,
        summary=summary,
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
        # 生成器返回结构化内容；在质量路由检查草稿前，
        # 先把校验结果和尝试次数写入 LangGraph 状态。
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
    # 质量检查是生成和持久化之间的纯判断节点，不修改内容本身；
    # 失败草稿会携带问题编码回到生成节点进行修订。
    report = quality_check(
        TeacherMaterialContent.model_validate(state["draft_content"])
    )
    if report.passed:
        return {
            "status": "quality_passed",
            "quality_issues": [],
            "attention_summary": None,
        }
    if state.get("quality_attempts", 0) < 2:
        return {
            "status": "generating",
            "quality_issues": report.issue_codes,
            "attention_summary": report.summary,
        }
    return {
        "status": "needs_attention",
        "quality_issues": report.issue_codes,
        "attention_summary": report.summary,
    }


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
    # checkpoint 会一直暂停，直到审批 outbox 恢复完全匹配的任务和版本；
    # 过期或格式错误的事件会让图继续保持等待状态。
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
