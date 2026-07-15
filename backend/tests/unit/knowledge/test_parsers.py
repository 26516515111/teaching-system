"""Behavioral tests for supported document parsers."""

import pytest

from teaching_learning.knowledge.parsers import (
    DocumentParseError,
    parse_document,
)
from teaching_learning.knowledge.service import DOCX_MIME, PDF_MIME, PPTX_MIME


@pytest.mark.parametrize(
    ("fixture_name", "mime_type", "expected_text", "location_key"),
    [
        ("sample_pdf_bytes", PDF_MIME, "Vector spaces", "page"),
        ("sample_docx_bytes", DOCX_MIME, "Matrices encode", "paragraph"),
        ("sample_pptx_bytes", PPTX_MIME, "Eigenvectors retain", "slide"),
    ],
)
def test_binary_parsers_return_located_text_blocks(
    request: pytest.FixtureRequest,
    fixture_name: str,
    mime_type: str,
    expected_text: str,
    location_key: str,
) -> None:
    blocks = parse_document(request.getfixturevalue(fixture_name), mime_type)

    matching = [block for block in blocks if expected_text in block.text]
    assert matching
    assert int(matching[0].location[location_key]) >= 1
    assert matching[0].metadata["mime_type"] == mime_type


def test_plain_text_parser_preserves_non_empty_line_locations() -> None:
    blocks = parse_document(b"First line\n\nThird line\n", "text/plain")

    assert [(block.text, block.location) for block in blocks] == [
        ("First line", {"line": 1}),
        ("Third line", {"line": 3}),
    ]


def test_markdown_parser_tracks_heading_context_and_line() -> None:
    markdown = b"# Algebra\n\nVector spaces.\n\n## Bases\nA basis spans a space.\n"

    blocks = parse_document(markdown, "text/markdown")

    basis = next(block for block in blocks if "basis spans" in block.text)
    assert basis.location == {"line": 6, "heading": "Bases"}
    assert basis.metadata["heading_path"] == ["Algebra", "Bases"]


@pytest.mark.parametrize(
    ("data", "mime_type"),
    [
        (b"\n \t\n", "text/plain"),
        (b"#  \n", "text/markdown"),
    ],
)
def test_empty_extractable_content_raises_stable_error(
    data: bytes, mime_type: str
) -> None:
    with pytest.raises(DocumentParseError, match="^document_has_no_extractable_text$"):
        parse_document(data, mime_type)


def test_unextractable_pdf_raises_stable_error() -> None:
    with pytest.raises(DocumentParseError, match="^document_parse_failed$"):
        parse_document(b"%PDF-not-valid", PDF_MIME)


def test_unsupported_mime_type_raises_stable_error() -> None:
    with pytest.raises(DocumentParseError, match="^unsupported_document_type$"):
        parse_document(b"anything", "application/rtf")
