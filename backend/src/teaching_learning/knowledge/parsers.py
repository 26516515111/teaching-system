"""Structured, location-aware parsing for accepted course documents."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO

from docx import Document as WordDocument
from pptx import Presentation
from pypdf import PdfReader

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
TEXT_MIME = "text/plain"
MARKDOWN_MIME = "text/markdown"

Location = dict[str, int | str]
Metadata = dict[str, object]


class DocumentParseError(ValueError):
    """A stable, user-safe document parsing failure."""


@dataclass(frozen=True)
class TextBlock:
    """Extracted text with a source location and parser metadata."""

    text: str
    location: Location
    metadata: Metadata


Parser = Callable[[bytes, str], list[TextBlock]]


def parse_document(data: bytes, mime_type: str) -> list[TextBlock]:
    """Parse one supported binary payload into non-empty located blocks."""

    parsers: dict[str, Parser] = {
        PDF_MIME: _parse_pdf,
        DOCX_MIME: _parse_docx,
        PPTX_MIME: _parse_pptx,
        TEXT_MIME: _parse_text,
        MARKDOWN_MIME: _parse_markdown,
    }
    parser = parsers.get(mime_type)
    if parser is None:
        raise DocumentParseError("unsupported_document_type")
    try:
        blocks = parser(data, mime_type)
    except DocumentParseError:
        raise
    except Exception as error:
        raise DocumentParseError("document_parse_failed") from error
    non_empty = [block for block in blocks if block.text.strip()]
    if not non_empty:
        raise DocumentParseError("document_has_no_extractable_text")
    return non_empty


def _parse_pdf(data: bytes, mime_type: str) -> list[TextBlock]:
    reader = PdfReader(BytesIO(data))
    return [
        TextBlock(
            text=text,
            location={"page": page_number},
            metadata={"mime_type": mime_type, "kind": "page"},
        )
        for page_number, page in enumerate(reader.pages, start=1)
        if (text := (page.extract_text() or "").strip())
    ]


def _parse_docx(data: bytes, mime_type: str) -> list[TextBlock]:
    document = WordDocument(BytesIO(data))
    return [
        TextBlock(
            text=text,
            location={"paragraph": paragraph_number},
            metadata={
                "mime_type": mime_type,
                "kind": "paragraph",
                "style": paragraph.style.name if paragraph.style is not None else None,
            },
        )
        for paragraph_number, paragraph in enumerate(document.paragraphs, start=1)
        if (text := paragraph.text.strip())
    ]


def _parse_pptx(data: bytes, mime_type: str) -> list[TextBlock]:
    presentation = Presentation(BytesIO(data))
    blocks: list[TextBlock] = []
    for slide_number, slide in enumerate(presentation.slides, start=1):
        for shape_number, shape in enumerate(slide.shapes, start=1):
            if not shape.has_text_frame:
                continue
            for paragraph_number, paragraph in enumerate(
                shape.text_frame.paragraphs, start=1
            ):
                text = paragraph.text.strip()
                if text:
                    blocks.append(
                        TextBlock(
                            text=text,
                            location={
                                "slide": slide_number,
                                "shape": shape_number,
                                "paragraph": paragraph_number,
                            },
                            metadata={
                                "mime_type": mime_type,
                                "kind": "slide_paragraph",
                            },
                        )
                    )
    return blocks


def _decode_utf8(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise DocumentParseError("document_parse_failed") from error


def _parse_text(data: bytes, mime_type: str) -> list[TextBlock]:
    return [
        TextBlock(
            text=text,
            location={"line": line_number},
            metadata={"mime_type": mime_type, "kind": "line"},
        )
        for line_number, line in enumerate(_decode_utf8(data).splitlines(), start=1)
        if (text := line.strip())
    ]


def _parse_markdown(data: bytes, mime_type: str) -> list[TextBlock]:
    lines = _decode_utf8(data).splitlines()
    blocks: list[TextBlock] = []
    headings: list[str] = []
    paragraph_lines: list[str] = []
    paragraph_start = 0

    def flush_paragraph() -> None:
        nonlocal paragraph_lines, paragraph_start
        text = " ".join(part.strip() for part in paragraph_lines).strip()
        if text:
            location: Location = {"line": paragraph_start}
            if headings:
                location["heading"] = headings[-1]
            blocks.append(
                TextBlock(
                    text=text,
                    location=location,
                    metadata={
                        "mime_type": mime_type,
                        "kind": "paragraph",
                        "heading_path": list(headings),
                    },
                )
            )
        paragraph_lines = []
        paragraph_start = 0

    for line_number, line in enumerate(lines, start=1):
        heading_match = re.match(r"^(#{1,6})\s*(.*?)\s*$", line)
        if heading_match:
            flush_paragraph()
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            if not title:
                continue
            headings = headings[: level - 1]
            headings.append(title)
            blocks.append(
                TextBlock(
                    text=title,
                    location={"line": line_number, "heading": title},
                    metadata={
                        "mime_type": mime_type,
                        "kind": "heading",
                        "heading_level": level,
                        "heading_path": list(headings),
                    },
                )
            )
        elif not line.strip():
            flush_paragraph()
        else:
            if not paragraph_lines:
                paragraph_start = line_number
            paragraph_lines.append(line)
    flush_paragraph()
    return blocks
