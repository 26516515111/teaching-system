"""Deterministic, offline PDF rendering through a delayed WeasyPrint import."""

from html import escape
from typing import cast

from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)


def render_safe_html(approved: ApprovedContent) -> str:
    """Build fixed local HTML without interpreting model-authored markup."""

    content = approved.version.content
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>Approved teaching artifact</title></head><body>",
        f"<h1>{escape(content.title)}</h1>",
        f"<p>Source version: {approved.source_version_id}</p>",
    ]
    if isinstance(content, StudentReviewContent):
        for section in content.sections:
            parts.extend(
                (
                    f"<h2>{escape(section.heading)}</h2>",
                    f"<p>{escape(section.body)}</p>",
                )
            )
    elif isinstance(content, TeacherMaterialContent):
        parts.append("<h2>Objectives</h2><ul>")
        parts.extend(f"<li>{escape(item)}</li>" for item in content.objectives)
        parts.append("</ul><h2>Lesson plan</h2>")
        for lesson_section in content.lesson.sections:
            parts.extend(
                (
                    f"<h3>{escape(lesson_section.heading)}</h3>",
                    f"<p>{escape(lesson_section.body)}</p>",
                )
            )
            parts.extend(
                f"<p>Objective: {escape(item)}</p>"
                for item in lesson_section.objectives
            )
            parts.extend(
                f"<p>Citation: [{escape(item)}]</p>"
                for item in lesson_section.citations
            )
        parts.append("<h2>Slides and speaker notes</h2>")
        for slide in content.slides:
            parts.append(f"<h3>{escape(slide.title)}</h3><ul>")
            parts.extend(f"<li>{escape(item)}</li>" for item in slide.bullets)
            parts.extend(
                (
                    "</ul>",
                    f"<p>Lesson section: {escape(slide.lesson_section)}</p>",
                    f"<p>Speaker notes: {escape(slide.speaker_notes)}</p>",
                )
            )
            parts.extend(
                f"<p>Citation: [{escape(item)}]</p>" for item in slide.citations
            )
        parts.append("<h2>References</h2>")
        parts.extend(
            f"<p>[{escape(item.id)}] {escape(item.source)} - {escape(item.locator)}</p>"
            for item in approved.citations
        )
    parts.append("</body></html>")
    return "".join(parts)


class WeasyPrintRenderer:
    def render(self, approved: ApprovedContent) -> bytes:
        from weasyprint import (  # type: ignore[import-untyped]
            CSS,
            HTML,
        )  # delayed: native dependency is format-specific

        html = render_safe_html(approved)
        css = CSS(
            string=(
                "@page { size: A4; margin: 18mm; }"
                "body { font-family: sans-serif; font-size: 11pt; }"
                "p { margin: 0 0 4pt 0; white-space: pre-wrap; }"
            )
        )

        def deny_remote(
            url: str, timeout: int = 10, ssl_context: object = None
        ) -> object:
            del timeout, ssl_context
            raise ValueError(f"external_resource_forbidden:{url}")

        rendered = HTML(string=html, url_fetcher=deny_remote).write_pdf(
            stylesheets=[css]
        )
        return cast(bytes, rendered)
