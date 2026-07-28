import io
import zipfile

import pytest

from teaching_learning.config import get_settings
from teaching_learning.knowledge import service
from teaching_learning.knowledge.models import Document
from teaching_learning.knowledge.service import (
    CONTENT_TYPES_NAMESPACE,
    DOCX_MIME,
    OOXML_MAIN_CONTENT_TYPE,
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


@pytest.mark.parametrize(
    "content_types",
    [
        [
            OOXML_MAIN_CONTENT_TYPE[DOCX_MIME],
            OOXML_MAIN_CONTENT_TYPE[DOCX_MIME],
        ],
        ["application/not-docx", OOXML_MAIN_CONTENT_TYPE[DOCX_MIME]],
    ],
)
def test_ooxml_rejects_duplicate_or_conflicting_main_part_overrides(
    content_types: list[str],
) -> None:
    overrides = "".join(
        f'<Override PartName="/word/document.xml" ContentType="{content_type}" />'
        for content_type in content_types
    )
    content = (f'<Types xmlns="{CONTENT_TYPES_NAMESPACE}">{overrides}</Types>').encode()

    with pytest.raises(UploadValidationError, match="ooxml_type_mismatch"):
        service._validate_ooxml_content_types(content, DOCX_MIME, "word/document.xml")


def test_document_storage_key_has_reference_count_index() -> None:
    assert "ix_documents_storage_key" in {
        index.name for index in Document.__table__.indexes
    }
