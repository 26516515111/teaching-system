"""Deterministic, offline PDF rendering through a delayed WeasyPrint import."""

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from html import escape
from pathlib import Path
from threading import Lock
from typing import cast

from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)

FONT_RELATIVE_PATH = Path("fonts/NotoSansCJKsc-VF.ttf")
FONT_SHA256 = "990c807e79c25662a5a9ecf7f971baeb2bf2eab9a559e5ecf15cdfdb8561d21f"
FONT_FAMILY = "Noto Sans CJK SC"
FONTTOOLS_EPOCH = "946684800"
_FONTTOOLS_EPOCH_LOCK = Lock()


class RendererUnavailableError(RuntimeError):
    """Raised when a deterministic renderer dependency is unavailable."""


@lru_cache(maxsize=None)
def _verified_font_path(prefix: Path) -> Path:
    font_path = prefix / FONT_RELATIVE_PATH
    try:
        with font_path.open("rb") as font_file:
            digest = hashlib.file_digest(font_file, "sha256").hexdigest()
    except OSError as error:
        raise RendererUnavailableError("renderer_unavailable") from error
    if digest != FONT_SHA256:
        raise RendererUnavailableError("renderer_unavailable")
    return font_path


def verified_font_path() -> Path:
    explicit = os.environ.get("ARTIFACT_FONT_PATH")
    if explicit:
        font_path = Path(explicit).resolve()
        try:
            digest = hashlib.sha256(font_path.read_bytes()).hexdigest()
        except OSError as error:
            raise RendererUnavailableError("renderer_unavailable") from error
        if digest != FONT_SHA256:
            raise RendererUnavailableError("renderer_unavailable")
        return font_path
    prefix = os.environ.get("CONDA_PREFIX")
    if not prefix:
        raise RendererUnavailableError("renderer_unavailable")
    return _verified_font_path(Path(prefix).resolve())


@contextmanager
def deterministic_fonttools_epoch() -> Iterator[None]:
    """Serialize the process-global epoch used while instancing variable fonts."""

    with _FONTTOOLS_EPOCH_LOCK:
        previous = os.environ.get("SOURCE_DATE_EPOCH")
        os.environ["SOURCE_DATE_EPOCH"] = FONTTOOLS_EPOCH
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop("SOURCE_DATE_EPOCH", None)
            else:
                os.environ["SOURCE_DATE_EPOCH"] = previous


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
            default_url_fetcher,
        )  # delayed: native dependency is format-specific

        font_path = verified_font_path()
        font_url = font_path.as_uri()
        html = render_safe_html(approved)
        css = CSS(
            string=(
                f"@font-face {{ font-family: '{FONT_FAMILY}'; "
                f"src: url('{font_url}') format('truetype'); }}"
                "@page { size: A4; margin: 18mm; }"
                f"body {{ font-family: '{FONT_FAMILY}'; font-size: 11pt; }}"
                "p { margin: 0 0 4pt 0; white-space: pre-wrap; }"
            )
        )

        def local_font_only(
            url: str, timeout: int = 10, ssl_context: object = None
        ) -> object:
            if url != font_url:
                raise ValueError("external_resource_forbidden")
            return default_url_fetcher(url, timeout=timeout, ssl_context=ssl_context)

        with deterministic_fonttools_epoch():
            rendered = HTML(string=html, url_fetcher=local_font_only).write_pdf(
                stylesheets=[css]
            )
        return cast(bytes, rendered)
