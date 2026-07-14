import io
import zipfile

import pytest

from teaching_learning.config import get_settings
from teaching_learning.knowledge import service
from teaching_learning.knowledge.service import (
    DOCX_MIME,
    UploadValidationError,
    validate_upload,
)


@pytest.mark.parametrize(
    "filename",
    [f"{'a' * 509}.txt", "unsafe\x00name.txt", "unsafe\nname.txt"],
)
def test_upload_rejects_unbounded_or_control_character_filename(
    filename: str,
) -> None:
    with pytest.raises(UploadValidationError, match="invalid_document_filename"):
        validate_upload(filename, "text/plain", b"lesson", get_settings())


def test_ooxml_member_limit_is_checked_before_zipfile_parsing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", b"types")
        archive.writestr("word/document.xml", b"document")
        archive.writestr("word/styles.xml", b"styles")
    monkeypatch.setattr(get_settings(), "max_ooxml_members", 2)

    def fail_if_parsed(*args: object, **kwargs: object) -> None:
        raise AssertionError("ZipFile parsed an archive beyond the member limit")

    monkeypatch.setattr(service.zipfile, "ZipFile", fail_if_parsed)

    with pytest.raises(UploadValidationError, match="ooxml_member_limit_exceeded"):
        service._validate_ooxml(buffer.getvalue(), DOCX_MIME, get_settings())
