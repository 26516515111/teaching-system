"""Offline DOCX and PDF rendering exposed by document-mcp."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from uuid import uuid4
from xml.sax.saxutils import escape

from docx import Document
from reportlab.lib.enums import TA_CENTER  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.styles import (  # type: ignore[import-untyped]
    ParagraphStyle,
    getSampleStyleSheet,
)
from reportlab.lib.units import mm  # type: ignore[import-untyped]
from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]
from reportlab.platypus import (  # type: ignore[import-untyped]
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from teaching_learning_mcp.models import ArtifactResult, Section

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_PDF_MIME = "application/pdf"
_UNSAFE_FILENAME = re.compile(r"[<>:\"/\\|?*\x00-\x1f]")


def _validate_content(title: str, sections: list[Section]) -> str:
    normalized_title = " ".join(title.split())
    if not normalized_title or len(normalized_title) > 300:
        raise ValueError("title_length_must_be_between_1_and_300")
    if not sections or len(sections) > 100:
        raise ValueError("sections_count_must_be_between_1_and_100")
    if sum(len(item.heading) + len(item.body) for item in sections) > 200_000:
        raise ValueError("document_content_too_large")
    return normalized_title


def _safe_stem(filename: str | None, title: str) -> str:
    candidate = Path(filename).stem if filename else title
    candidate = _UNSAFE_FILENAME.sub("-", candidate).strip(" .-")
    candidate = re.sub(r"\s+", "-", candidate)[:100]
    return candidate or "document"


def _write_atomic(output_dir: Path, filename: str, data: bytes) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    if not output_dir.is_dir():
        raise ValueError("output_dir_must_be_directory")
    descriptor, temporary_name = tempfile.mkstemp(dir=output_dir, prefix=".mcp-")
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        destination = output_dir / filename
        temporary_path.replace(destination)
        return destination.resolve()
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def _artifact_result(
    *, artifact_id: str, format_name: str, path: Path, mime_type: str, data: bytes
) -> dict[str, object]:
    result = ArtifactResult(
        artifact_id=artifact_id,
        format=format_name,
        filename=path.name,
        path=str(path),
        mime_type=mime_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )
    return result.model_dump(mode="json")


class DocumentTools:
    def __init__(self, *, output_dir: Path, pdf_font_path: Path | None = None) -> None:
        self._output_dir = output_dir.resolve()
        self._pdf_font_path = pdf_font_path

    async def create_word_document(
        self, title: str, sections: list[Section], filename: str | None = None
    ) -> dict[str, object]:
        """将结构化标题和章节渲染为 DOCX，并返回制品元数据。"""

        normalized_title = _validate_content(title, sections)
        document = Document()
        properties = document.core_properties
        properties.title = normalized_title
        properties.author = "TeachingLearning MCP"
        document.add_heading(normalized_title, level=0)
        for section in sections:
            document.add_heading(section.heading, level=1)
            document.add_paragraph(section.body)
        from io import BytesIO

        output = BytesIO()
        document.save(output)
        data = output.getvalue()
        artifact_id = str(uuid4())
        output_name = f"{_safe_stem(filename, normalized_title)}-{artifact_id[:8]}.docx"
        path = _write_atomic(self._output_dir, output_name, data)
        return _artifact_result(
            artifact_id=artifact_id,
            format_name="docx",
            path=path,
            mime_type=_DOCX_MIME,
            data=data,
        )

    async def create_pdf_document(
        self, title: str, sections: list[Section], filename: str | None = None
    ) -> dict[str, object]:
        """将结构化标题和章节渲染为 PDF，并返回制品元数据。"""

        normalized_title = _validate_content(title, sections)
        from io import BytesIO

        output = BytesIO()
        font_name = self._pdf_font_name()
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "McpTitle",
            parent=styles["Title"],
            fontName=font_name,
            alignment=TA_CENTER,
            fontSize=20,
            leading=26,
            spaceAfter=12,
        )
        heading_style = ParagraphStyle(
            "McpHeading",
            parent=styles["Heading1"],
            fontName=font_name,
            fontSize=14,
            leading=20,
            spaceBefore=8,
            spaceAfter=6,
        )
        body_style = ParagraphStyle(
            "McpBody",
            parent=styles["BodyText"],
            fontName=font_name,
            fontSize=10.5,
            leading=16,
        )
        story: list[object] = [Paragraph(escape(normalized_title), title_style)]
        for section in sections:
            story.extend(
                [
                    Paragraph(escape(section.heading), heading_style),
                    Paragraph(escape(section.body).replace("\n", "<br/>"), body_style),
                    Spacer(1, 3 * mm),
                ]
            )
        pdf = SimpleDocTemplate(
            output,
            pagesize=A4,
            rightMargin=18 * mm,
            leftMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
            title=normalized_title,
            author="TeachingLearning MCP",
        )
        pdf.build(story)
        data = output.getvalue()
        artifact_id = str(uuid4())
        output_name = f"{_safe_stem(filename, normalized_title)}-{artifact_id[:8]}.pdf"
        path = _write_atomic(self._output_dir, output_name, data)
        return _artifact_result(
            artifact_id=artifact_id,
            format_name="pdf",
            path=path,
            mime_type=_PDF_MIME,
            data=data,
        )

    def _pdf_font_name(self) -> str:
        candidates = [
            self._pdf_font_path,
            Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc",
            Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ]
        for candidate in candidates:
            if candidate is not None and candidate.is_file():
                name = "TeachingLearningMcpFont"
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name, str(candidate)))
                return name
        return "Helvetica"
