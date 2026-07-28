from io import BytesIO
from zipfile import ZipFile

import pytest

from teaching_learning.smoke import (
    SmokeError,
    csrf_headers,
    validate_docx,
    validate_markdown,
    validate_pdf,
    validate_pptx,
)


class CookieJar:
    def __init__(self, value: str | None) -> None:
        self._value = value

    def get(self, name: str) -> str | None:
        assert name == "csrf_token"
        return self._value


def _zip(member: str, data: bytes) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(member, data)
    return output.getvalue()


def test_csrf_headers_require_cookie_and_set_origin_and_request_id() -> None:
    headers = csrf_headers(CookieJar("token"), "http://localhost:8080")
    assert headers["X-CSRF-Token"] == "token"
    assert headers["Origin"] == "http://localhost:8080"
    assert headers["X-Request-ID"].startswith("smoke-")
    with pytest.raises(SmokeError, match="csrf_cookie_missing"):
        csrf_headers(CookieJar(None), "http://localhost:8080")


def test_artifact_validators_reject_empty_or_malformed_payloads() -> None:
    assert validate_markdown(b"# Review\n")
    assert validate_docx(_zip("word/document.xml", b"<document/>"))
    assert validate_pptx(_zip("ppt/presentation.xml", b"<presentation/>"))
    with pytest.raises(SmokeError):
        validate_markdown(b"  ")
    with pytest.raises(SmokeError):
        validate_docx(b"not-a-zip")
    with pytest.raises(SmokeError):
        validate_pptx(_zip("wrong", b"x"))
    with pytest.raises(SmokeError):
        validate_pdf(b"not-pdf")
