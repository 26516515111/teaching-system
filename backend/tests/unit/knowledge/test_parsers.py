"""Behavioral tests for supported document parsers."""

import base64
import zlib
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf._page import PageObject
from pypdf.generic import ArrayObject, EncodedStreamObject, NameObject

from teaching_learning.knowledge.document_formats import SUPPORTED_DOCUMENT_TYPES
from teaching_learning.knowledge.parsers import (
    DOCX_MIME,
    MARKDOWN_MIME,
    PDF_MIME,
    PPTX_MIME,
    TEXT_MIME,
    DocumentParseError,
    parse_document,
)
from teaching_learning.knowledge.pdf_preflight import preflight_pdf_page_contents
from teaching_learning.knowledge.service import ALLOWED_DOCUMENT_TYPES


def test_upload_and_parser_formats_share_one_canonical_definition() -> None:
    assert ALLOWED_DOCUMENT_TYPES is SUPPORTED_DOCUMENT_TYPES


def test_fixture_path_loader_is_deterministic(
    fixture_path: Callable[[str], Path],
) -> None:
    names = ["sample.pdf", "sample.docx", "sample.pptx", "sample.txt", "sample.md"]

    first = {name: fixture_path(name).read_bytes() for name in names}
    second = {name: fixture_path(name).read_bytes() for name in reversed(names)}

    assert second == first


@pytest.mark.parametrize(
    ("fixture_name", "mime_type", "expected_text", "location_key"),
    [
        ("sample.pdf", PDF_MIME, "Vector spaces", "page"),
        ("sample.docx", DOCX_MIME, "Matrices encode", "paragraph"),
        ("sample.pptx", PPTX_MIME, "Eigenvectors retain", "slide"),
        ("sample.txt", TEXT_MIME, "Third line", "line"),
        ("sample.md", MARKDOWN_MIME, "basis spans", "line"),
    ],
)
def test_supported_parsers_return_located_text_blocks(
    fixture_path: Callable[[str], Path],
    fixture_name: str,
    mime_type: str,
    expected_text: str,
    location_key: str,
) -> None:
    path = fixture_path(fixture_name)
    blocks = parse_document(path.read_bytes(), mime_type)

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


def test_text_parser_rejects_extracted_character_budget_early() -> None:
    with pytest.raises(DocumentParseError, match="^document_character_limit_exceeded$"):
        parse_document(
            b"123456",
            TEXT_MIME,
            max_extracted_characters=5,
            max_pages=2,
            max_blocks=2,
        )


def test_text_parser_rejects_source_block_budget_early() -> None:
    with pytest.raises(DocumentParseError, match="^document_block_limit_exceeded$"):
        parse_document(
            b"one\ntwo\nthree",
            TEXT_MIME,
            max_extracted_characters=100,
            max_pages=2,
            max_blocks=2,
        )


def test_pdf_parser_rejects_page_budget_before_extraction(
    sample_pdf_bytes: bytes,
) -> None:
    with pytest.raises(DocumentParseError, match="^document_page_limit_exceeded$"):
        parse_document(
            sample_pdf_bytes,
            PDF_MIME,
            max_extracted_characters=1000,
            max_pages=0,
            max_blocks=10,
        )


def test_pdf_decoded_content_budget_rejects_before_extract_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    stream = EncodedStreamObject()
    stream._data = zlib.compress(b"BT (safe) Tj ET " + b" " * 100_000)  # noqa: SLF001
    stream[NameObject("/Filter")] = NameObject("/FlateDecode")
    page[NameObject("/Contents")] = writer._add_object(stream)  # noqa: SLF001
    output = BytesIO()
    writer.write(output)
    extract_called = False
    unbounded_decode_called = False

    def forbidden_extract(self: PageObject, *args: object, **kwargs: object) -> str:
        del self, args, kwargs
        nonlocal extract_called
        extract_called = True
        raise AssertionError("extract_text must not run before PDF stream preflight")

    def forbidden_get_data(self: EncodedStreamObject) -> bytes:
        del self
        nonlocal unbounded_decode_called
        unbounded_decode_called = True
        raise AssertionError(
            "pypdf get_data must not decompress before budget rejection"
        )

    monkeypatch.setattr(PageObject, "extract_text", forbidden_extract)
    monkeypatch.setattr(EncodedStreamObject, "get_data", forbidden_get_data)

    with pytest.raises(
        DocumentParseError, match="^document_pdf_content_stream_limit_exceeded$"
    ):
        parse_document(
            output.getvalue(),
            PDF_MIME,
            max_pdf_encoded_stream_bytes=10_000,
            max_pdf_decoded_stream_bytes=1_024,
            max_pdf_stream_ratio=20,
        )

    assert extract_called is False
    assert unbounded_decode_called is False


def test_pdf_preflight_handles_multiple_indirect_filter_chains_without_length() -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    first_plain = b"BT (first) Tj ET"
    first_stream = EncodedStreamObject()
    first_stream._data = zlib.compress(first_plain)  # noqa: SLF001
    first_stream[NameObject("/Filter")] = NameObject("/FlateDecode")
    second_plain = b"BT (second) Tj ET"
    second_stream = EncodedStreamObject()
    second_stream._data = base64.a85encode(  # noqa: SLF001
        zlib.compress(second_plain), adobe=True
    )
    second_stream[NameObject("/Filter")] = ArrayObject(
        [NameObject("/ASCII85Decode"), NameObject("/FlateDecode")]
    )
    page[NameObject("/Contents")] = ArrayObject(
        [writer._add_object(first_stream), writer._add_object(second_stream)]  # noqa: SLF001
    )
    output = BytesIO()
    writer.write(output)
    parsed_page = PdfReader(BytesIO(output.getvalue())).pages[0]
    raw_contents = parsed_page.raw_get("/Contents")
    assert isinstance(raw_contents, ArrayObject)
    for reference in raw_contents:
        stream = reference.get_object()
        if "/Length" in stream:
            del stream["/Length"]

    encoded, decoded = preflight_pdf_page_contents(
        parsed_page,
        max_encoded_bytes=10_000,
        max_decoded_bytes=10_000,
        max_compression_ratio=100,
    )

    assert encoded > 0
    assert decoded == len(first_plain) + len(second_plain)
