"""Stable UTF-8 Markdown rendering."""

from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)


class MarkdownRenderer:
    def render(self, approved: ApprovedContent) -> bytes:
        content = approved.version.content
        lines = [
            f"# {content.title}",
            "",
            f"Source version: `{approved.source_version_id}`",
            "",
        ]
        if isinstance(content, StudentReviewContent):
            for section in content.sections:
                lines.extend((f"## {section.heading}", "", section.body, ""))
        elif isinstance(content, TeacherMaterialContent):
            lines.extend(("## Objectives", ""))
            lines.extend(f"- {objective}" for objective in content.objectives)
            lines.extend(("", "## Lesson plan", ""))
            for lesson_section in content.lesson.sections:
                lines.extend(
                    (
                        f"### {lesson_section.heading}",
                        "",
                        lesson_section.body,
                        "",
                    )
                )
                lines.extend(
                    f"- Objective: {item}" for item in lesson_section.objectives
                )
                lines.extend(
                    f"- Citation: [{item}]" for item in lesson_section.citations
                )
                lines.append("")
            lines.extend(("## Slides and speaker notes", ""))
            for slide in content.slides:
                lines.extend((f"### {slide.title}", ""))
                lines.extend(f"- {bullet}" for bullet in slide.bullets)
                lines.extend(("", f"Speaker notes: {slide.speaker_notes}", ""))
            lines.extend(("## References", ""))
            lines.extend(
                f"- [{citation.id}] {citation.source} — {citation.locator}"
                for citation in approved.citations
            )
            lines.append("")
        return "\n".join(lines).encode("utf-8")
