"""Shared, non-interactive HTTP smoke-test helpers."""

from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
from typing import Protocol
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader


class SmokeError(RuntimeError):
    """A smoke contract failed and the CLI must exit non-zero."""


class CookieSource(Protocol):
    def get(self, name: str) -> str | None: ...


def csrf_headers(cookies: CookieSource, origin: str) -> dict[str, str]:
    token = cookies.get("csrf_token")
    if not token:
        raise SmokeError("csrf_cookie_missing")
    return {
        "Origin": origin.rstrip("/"),
        "X-CSRF-Token": token,
        "X-Request-ID": f"smoke-{uuid4()}",
    }


def validate_markdown(data: bytes) -> bool:
    if not data.decode("utf-8", errors="strict").strip():
        raise SmokeError("markdown_empty")
    return True


def _validate_ooxml(data: bytes, required_member: str) -> bool:
    try:
        with ZipFile(BytesIO(data)) as archive:
            if required_member not in archive.namelist():
                raise SmokeError("ooxml_required_member_missing")
            if not archive.read(required_member).strip():
                raise SmokeError("ooxml_required_member_empty")
    except (BadZipFile, OSError) as error:
        raise SmokeError("invalid_ooxml") from error
    return True


def validate_docx(data: bytes) -> bool:
    return _validate_ooxml(data, "word/document.xml")


def validate_pptx(data: bytes) -> bool:
    return _validate_ooxml(data, "ppt/presentation.xml")


def validate_pdf(data: bytes) -> bool:
    if not data.startswith(b"%PDF-"):
        raise SmokeError("invalid_pdf_header")
    try:
        reader = PdfReader(BytesIO(data))
        text = "".join(page.extract_text() or "" for page in reader.pages)
    except Exception as error:
        raise SmokeError("invalid_pdf") from error
    if not text.strip():
        raise SmokeError("pdf_text_empty")
    return True


def require_mapping(value: object, *, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise SmokeError(f"{name}_invalid")
    return value
