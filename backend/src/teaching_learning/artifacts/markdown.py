"""Stable UTF-8 Markdown rendering."""

import re
from html import escape

from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)

MARKDOWN_CONTROL = re.compile(r"([\\`*{}\[\]()#+\-.!_|>~^$])")


def escape_markdown_literal(text: str) -> str:
    """Keep model-authored text literal in Markdown and disable raw HTML."""

    html_safe = escape(text, quote=False)
    return MARKDOWN_CONTROL.sub(r"\\\1", html_safe)


class MarkdownRenderer:
    def render(self, approved: ApprovedContent) -> bytes:
        content = approved.version.content
        lines = [
            f"# {escape_markdown_literal(content.title)}",
            "",
            f"Source version: `{approved.source_version_id}`",
            "",
        ]
        if isinstance(content, StudentReviewContent):
            for section in content.sections:
                lines.extend(
                    (
                        f"## {escape_markdown_literal(section.heading)}",
                        "",
                        escape_markdown_literal(section.body),
                        "",
                    )
                )
        elif isinstance(content, TeacherMaterialContent):
            lines.extend(("## Objectives", ""))
            lines.extend(
                f"- {escape_markdown_literal(objective)}"
                for objective in content.objectives
            )
            lines.extend(("", "## Lesson plan", ""))
            for lesson_section in content.lesson.sections:
                lines.extend(
                    (
                        f"### {escape_markdown_literal(lesson_section.heading)}",
                        "",
                        escape_markdown_literal(lesson_section.body),
                        "",
                    )
                )
                lines.extend(
                    f"- Objective: {escape_markdown_literal(item)}"
                    for item in lesson_section.objectives
                )
                lines.extend(
                    f"- Citation: [{escape_markdown_literal(item)}]"
                    for item in lesson_section.citations
                )
                lines.append("")
            lines.extend(("## Slides and speaker notes", ""))
            for slide in content.slides:
                lines.extend((f"### {escape_markdown_literal(slide.title)}", ""))
                lines.extend(
                    f"- {escape_markdown_literal(bullet)}" for bullet in slide.bullets
                )
                lines.extend(
                    (
                        "",
                        "Lesson section: "
                        f"{escape_markdown_literal(slide.lesson_section)}",
                        "Speaker notes: "
                        f"{escape_markdown_literal(slide.speaker_notes)}",
                    )
                )
                lines.extend(
                    f"- Citation: [{escape_markdown_literal(item)}]"
                    for item in slide.citations
                )
                lines.append("")
            lines.extend(("## References", ""))
            lines.extend(
                f"- [{escape_markdown_literal(citation.id)}] "
                f"{escape_markdown_literal(citation.source)} - "
                f"{escape_markdown_literal(citation.locator)}"
                for citation in approved.citations
            )
            lines.append("")
        return "\n".join(lines).encode("utf-8")
