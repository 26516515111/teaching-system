"""Structured, location-aware parsing for accepted course documents."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from typing import Protocol

from docx import Document as WordDocument
from pptx import Presentation
from pypdf import PdfReader

from teaching_learning.knowledge.document_formats import (
    DOCX_MIME,
    MARKDOWN_MIME,
    PDF_MIME,
    PPTX_MIME,
    TEXT_MIME,
)
from teaching_learning.knowledge.pdf_preflight import (
    PDF_MAX_CONTENT_STREAM_RATIO,
    PDF_MAX_DECODED_CONTENT_BYTES,
    PDF_MAX_ENCODED_CONTENT_BYTES,
    PdfContentBudgetError,
    preflight_pdf_page_contents,
)

DEFAULT_MAX_EXTRACTED_CHARACTERS = 2_000_000
DEFAULT_MAX_PAGES = 2_000
DEFAULT_MAX_BLOCKS = 20_000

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


class Parser(Protocol):
    def __call__(
        self,
        data: bytes,
        mime_type: str,
        *,
        max_extracted_characters: int,
        max_pages: int,
        max_blocks: int,
        max_pdf_encoded_stream_bytes: int,
        max_pdf_decoded_stream_bytes: int,
        max_pdf_stream_ratio: int,
    ) -> list[TextBlock]: ...


@dataclass
class _ExtractionBudget:
    max_characters: int
    max_blocks: int
    characters: int = 0
    blocks: int = 0

    def account(self, text: str) -> None:
        self.blocks += 1
        if self.blocks > self.max_blocks:
            raise DocumentParseError("document_block_limit_exceeded")
        self.characters += len(text)
        if self.characters > self.max_characters:
            raise DocumentParseError("document_character_limit_exceeded")


def parse_document(
    data: bytes,
    mime_type: str,
    *,
    max_extracted_characters: int = DEFAULT_MAX_EXTRACTED_CHARACTERS,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_blocks: int = DEFAULT_MAX_BLOCKS,
    max_pdf_encoded_stream_bytes: int = PDF_MAX_ENCODED_CONTENT_BYTES,
    max_pdf_decoded_stream_bytes: int = PDF_MAX_DECODED_CONTENT_BYTES,
    max_pdf_stream_ratio: int = PDF_MAX_CONTENT_STREAM_RATIO,
) -> list[TextBlock]:
    """Parse one supported binary payload into non-empty located blocks."""

    parsers: dict[
        str,
        Callable[[bytes, str, _ExtractionBudget, int], list[TextBlock]],
    ] = {
        DOCX_MIME: _parse_docx,
        PPTX_MIME: _parse_pptx,
        TEXT_MIME: _parse_text,
        MARKDOWN_MIME: _parse_markdown,
    }
    parser = parsers.get(mime_type)
    if mime_type != PDF_MIME and parser is None:
        raise DocumentParseError("unsupported_document_type")
    if (
        min(
            max_extracted_characters,
            max_pages,
            max_blocks,
            max_pdf_encoded_stream_bytes,
            max_pdf_decoded_stream_bytes,
            max_pdf_stream_ratio,
        )
        < 0
    ):
        raise DocumentParseError("invalid_document_limits")
    budget = _ExtractionBudget(max_extracted_characters, max_blocks)
    try:
        if mime_type == PDF_MIME:
            blocks = _parse_pdf(
                data,
                mime_type,
                budget,
                max_pages,
                max_pdf_encoded_stream_bytes,
                max_pdf_decoded_stream_bytes,
                max_pdf_stream_ratio,
            )
        else:
            assert parser is not None
            blocks = parser(data, mime_type, budget, max_pages)
    except PdfContentBudgetError as error:
        raise DocumentParseError(str(error)) from error
    except DocumentParseError:
        raise
    except Exception as error:
        raise DocumentParseError("document_parse_failed") from error
    non_empty = [block for block in blocks if block.text.strip()]
    if not non_empty:
        raise DocumentParseError("document_has_no_extractable_text")
    return non_empty


def _parse_pdf(
    data: bytes,
    mime_type: str,
    budget: _ExtractionBudget,
    max_pages: int,
    max_encoded_stream_bytes: int,
    max_decoded_stream_bytes: int,
    max_stream_ratio: int,
) -> list[TextBlock]:
    reader = PdfReader(BytesIO(data))
    if len(reader.pages) > max_pages:
        raise DocumentParseError("document_page_limit_exceeded")
    total_encoded = 0
    total_decoded = 0
    for page in reader.pages:
        encoded, decoded = preflight_pdf_page_contents(
            page,
            max_encoded_bytes=max_encoded_stream_bytes - total_encoded,
            max_decoded_bytes=max_decoded_stream_bytes - total_decoded,
            max_compression_ratio=max_stream_ratio,
        )
        total_encoded += encoded
        total_decoded += decoded
        if total_decoded > max(total_encoded * max_stream_ratio, 1):
            raise DocumentParseError("document_pdf_content_stream_limit_exceeded")
    blocks: list[TextBlock] = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            budget.account(text)
            blocks.append(
                TextBlock(
                    text=text,
                    location={"page": page_number},
                    metadata={"mime_type": mime_type, "kind": "page"},
                )
            )
    return blocks


def _parse_docx(
    data: bytes, mime_type: str, budget: _ExtractionBudget, max_pages: int
) -> list[TextBlock]:
    del max_pages
    document = WordDocument(BytesIO(data))
    blocks: list[TextBlock] = []
    for paragraph_number, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text.strip()
        if text:
            budget.account(text)
            blocks.append(
                TextBlock(
                    text=text,
                    location={"paragraph": paragraph_number},
                    metadata={
                        "mime_type": mime_type,
                        "kind": "paragraph",
                        "style": (
                            paragraph.style.name
                            if paragraph.style is not None
                            else None
                        ),
                    },
                )
            )
    return blocks


def _parse_pptx(
    data: bytes, mime_type: str, budget: _ExtractionBudget, max_pages: int
) -> list[TextBlock]:
    presentation = Presentation(BytesIO(data))
    if len(presentation.slides) > max_pages:
        raise DocumentParseError("document_page_limit_exceeded")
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
                    budget.account(text)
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


def _parse_text(
    data: bytes, mime_type: str, budget: _ExtractionBudget, max_pages: int
) -> list[TextBlock]:
    del max_pages
    blocks: list[TextBlock] = []
    for line_number, line in enumerate(_decode_utf8(data).splitlines(), start=1):
        text = line.strip()
        if text:
            budget.account(text)
            blocks.append(
                TextBlock(
                    text=text,
                    location={"line": line_number},
                    metadata={"mime_type": mime_type, "kind": "line"},
                )
            )
    return blocks


def _parse_markdown(
    data: bytes, mime_type: str, budget: _ExtractionBudget, max_pages: int
) -> list[TextBlock]:
    del max_pages
    lines = _decode_utf8(data).splitlines()
    blocks: list[TextBlock] = []
    headings: list[str] = []
    paragraph_lines: list[str] = []
    paragraph_start = 0

    def flush_paragraph() -> None:
        nonlocal paragraph_lines, paragraph_start
        text = " ".join(part.strip() for part in paragraph_lines).strip()
        if text:
            budget.account(text)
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
            budget.account(title)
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
