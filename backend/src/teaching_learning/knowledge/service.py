"""Secure document validation, persistence, visibility, and cleanup."""

import hashlib
import io
import struct
import unicodedata
import zipfile
from pathlib import PurePosixPath, PureWindowsPath
from uuid import UUID
from xml.etree import ElementTree

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.config import Settings
from teaching_learning.courses.models import Course
from teaching_learning.identity.models import User, UserRole
from teaching_learning.knowledge.document_formats import (
    DOCX_MIME,
    PDF_MIME,
    PPTX_MIME,
    SUPPORTED_DOCUMENT_TYPES,
)
from teaching_learning.knowledge.models import Document, DocumentState
from teaching_learning.providers.embeddings import EmbeddingProvider
from teaching_learning.providers.storage import ObjectStorage

ALLOWED_DOCUMENT_TYPES = SUPPORTED_DOCUMENT_TYPES
OOXML_REQUIRED_MEMBER = {
    DOCX_MIME: "word/document.xml",
    PPTX_MIME: "ppt/presentation.xml",
}
OOXML_MAIN_CONTENT_TYPE = {
    DOCX_MIME: (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document."
        "main+xml"
    ),
    PPTX_MIME: (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation."
        "main+xml"
    ),
}
CONTENT_TYPES_MEMBER = "[Content_Types].xml"
CONTENT_TYPES_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/content-types"
MAX_DOCUMENT_FILENAME_LENGTH = 512
ZIP_EOCD_SIGNATURE = b"PK\x05\x06"
ZIP_CENTRAL_DIRECTORY_SIGNATURE = b"PK\x01\x02"
ZIP_EOCD_SIZE = 22
ZIP_CENTRAL_DIRECTORY_HEADER_SIZE = 46


class UploadValidationError(ValueError):
    """Raised for a rejected filename, MIME type, signature, or archive."""


class DocumentNotFoundError(LookupError):
    """Raised when a document does not exist in the requested course."""


class IngestionUnavailableError(RuntimeError):
    """Raised when embedding/provider infrastructure cannot finish ingestion."""


def validate_upload(
    filename: str, mime_type: str, data: bytes, settings: Settings
) -> None:
    if len(filename) > MAX_DOCUMENT_FILENAME_LENGTH or any(
        unicodedata.category(character) == "Cc" for character in filename
    ):
        raise UploadValidationError("invalid_document_filename")
    expected_suffix = ALLOWED_DOCUMENT_TYPES.get(mime_type)
    suffix = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if expected_suffix is None or suffix != expected_suffix:
        raise UploadValidationError("document_type_mismatch")
    if len(data) > settings.max_upload_bytes:
        raise UploadValidationError("document_too_large")
    if mime_type == PDF_MIME:
        if not data.startswith(b"%PDF-"):
            raise UploadValidationError("invalid_pdf_signature")
        return
    if mime_type in OOXML_REQUIRED_MEMBER:
        _validate_ooxml(data, mime_type, settings)
        return
    if b"\x00" in data:
        raise UploadValidationError("binary_text_document")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UploadValidationError("invalid_utf8_document") from error


def _validate_ooxml(data: bytes, mime_type: str, settings: Settings) -> None:
    if not data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        raise UploadValidationError("invalid_ooxml_signature")
    _preflight_zip_directory(data, settings.max_ooxml_members)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) > settings.max_ooxml_members:
                raise UploadValidationError("ooxml_member_limit_exceeded")
            if (
                sum(member.file_size for member in members)
                > settings.max_ooxml_uncompressed_bytes
            ):
                raise UploadValidationError("ooxml_size_limit_exceeded")
            names: set[str] = set()
            for member in members:
                _validate_zip_member(member)
                if member.filename in names:
                    raise UploadValidationError("duplicate_ooxml_member")
                names.add(member.filename)
            required_member = OOXML_REQUIRED_MEMBER[mime_type]
            if required_member not in names or CONTENT_TYPES_MEMBER not in names:
                raise UploadValidationError("ooxml_type_mismatch")
            _validate_ooxml_content_types(
                archive.read(CONTENT_TYPES_MEMBER), mime_type, required_member
            )
    except (zipfile.BadZipFile, ValueError, RuntimeError) as error:
        if isinstance(error, UploadValidationError):
            raise
        raise UploadValidationError("invalid_ooxml_archive") from error


def _preflight_zip_directory(data: bytes, max_members: int) -> None:
    """Bound central-directory parsing before constructing ``ZipFile``."""

    search_start = max(0, len(data) - ZIP_EOCD_SIZE - 0xFFFF)
    eocd_offset = data.rfind(ZIP_EOCD_SIGNATURE, search_start)
    while eocd_offset >= 0:
        if eocd_offset + ZIP_EOCD_SIZE <= len(data):
            comment_length = struct.unpack_from("<H", data, eocd_offset + 20)[0]
            if eocd_offset + ZIP_EOCD_SIZE + comment_length == len(data):
                break
        eocd_offset = data.rfind(ZIP_EOCD_SIGNATURE, search_start, eocd_offset)
    if eocd_offset < 0:
        raise UploadValidationError("invalid_ooxml_archive")

    (
        disk_number,
        central_directory_disk,
        members_on_disk,
        total_members,
        directory_size,
        directory_offset,
    ) = struct.unpack_from("<4H2I", data, eocd_offset + 4)
    if (
        disk_number != 0
        or central_directory_disk != 0
        or members_on_disk != total_members
    ):
        raise UploadValidationError("invalid_ooxml_archive")
    if total_members == 0xFFFF or total_members > max_members:
        raise UploadValidationError("ooxml_member_limit_exceeded")

    directory_end = directory_offset + directory_size
    if directory_end != eocd_offset or directory_end > len(data):
        raise UploadValidationError("invalid_ooxml_archive")
    position = directory_offset
    parsed_members = 0
    while position < directory_end:
        if (
            position + ZIP_CENTRAL_DIRECTORY_HEADER_SIZE > directory_end
            or data[position : position + 4] != ZIP_CENTRAL_DIRECTORY_SIGNATURE
        ):
            raise UploadValidationError("invalid_ooxml_archive")
        filename_length, extra_length, comment_length = struct.unpack_from(
            "<3H", data, position + 28
        )
        position += (
            ZIP_CENTRAL_DIRECTORY_HEADER_SIZE
            + filename_length
            + extra_length
            + comment_length
        )
        parsed_members += 1
        if parsed_members > max_members:
            raise UploadValidationError("ooxml_member_limit_exceeded")
    if position != directory_end or parsed_members != total_members:
        raise UploadValidationError("invalid_ooxml_archive")


def _validate_ooxml_content_types(
    content: bytes, mime_type: str, required_member: str
) -> None:
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise UploadValidationError("invalid_ooxml_content_types") from error
    if root.tag != f"{{{CONTENT_TYPES_NAMESPACE}}}Types":
        raise UploadValidationError("invalid_ooxml_content_types")
    expected_content_type = OOXML_MAIN_CONTENT_TYPE[mime_type]
    override_tag = f"{{{CONTENT_TYPES_NAMESPACE}}}Override"
    main_part_overrides = [
        override
        for override in root.findall(override_tag)
        if override.get("PartName") == f"/{required_member}"
    ]
    if (
        len(main_part_overrides) != 1
        or main_part_overrides[0].get("ContentType") != expected_content_type
    ):
        raise UploadValidationError("ooxml_type_mismatch")


def _validate_zip_member(member: zipfile.ZipInfo) -> None:
    name = member.filename
    pure_name = PurePosixPath(name)
    if (
        member.flag_bits & 0x1
        or "\\" in name
        or pure_name.is_absolute()
        or bool(PureWindowsPath(name).drive)
        or any(part in {"", ".", ".."} for part in pure_name.parts)
    ):
        raise UploadValidationError("unsafe_ooxml_member")


async def create_document(
    session: AsyncSession,
    course: Course,
    uploader: User,
    *,
    filename: str,
    mime_type: str,
    data: bytes,
    storage: ObjectStorage,
) -> Document:
    storage_key = storage.key_for(filename, data)
    await _lock_storage_key(session, storage_key)
    object_existed: bool | None = None
    try:
        object_existed = storage.exists(storage_key)
        written_key = storage.put_bytes(filename, data)
        if written_key != storage_key:
            raise RuntimeError("object_storage_key_changed")
        document = Document(
            course_id=course.id,
            uploader_id=uploader.id,
            original_filename=filename,
            mime_type=mime_type,
            content_hash=hashlib.sha256(data).hexdigest(),
            storage_key=storage_key,
            state=DocumentState.PENDING,
            error_summary=None,
        )
        session.add(document)
        await session.commit()
    except BaseException:
        await session.rollback()
        if object_existed is False:
            await _delete_unreferenced_object(session, storage_key, storage)
        raise
    return document


async def ingest_document_sync(
    session: AsyncSession,
    document: Document,
    *,
    storage: ObjectStorage,
    embedding_provider: EmbeddingProvider,
) -> Document:
    """Run the canonical ingestion graph before an upload response is returned."""

    from teaching_learning.config import get_settings
    from teaching_learning.workflows.common.capabilities.ingestion_graph import (
        IngestionDependencies,
        build_ingestion_graph,
    )

    settings = get_settings()
    result = await build_ingestion_graph(
        IngestionDependencies(
            session=session,
            storage=storage,
            embedding_provider=embedding_provider,
            chunk_size=settings.ingestion_chunk_size,
            chunk_overlap=settings.ingestion_chunk_overlap,
            max_extracted_characters=settings.ingestion_max_extracted_characters,
        )
    ).ainvoke({"document_id": document.id})
    await session.refresh(document)
    if (
        document.state is not DocumentState.READY
        or result.get("status") is not DocumentState.READY
    ):
        error = str(
            document.error_summary or result.get("error_summary") or "ingestion_failed"
        )
        if error.startswith("embedding_failed"):
            raise IngestionUnavailableError(error)
        raise UploadValidationError(error)
    return document


def _storage_key_lock_id(storage_key: str) -> int:
    digest = hashlib.sha256(storage_key.encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


async def _lock_storage_key(session: AsyncSession, storage_key: str) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"),
        {"lock_id": _storage_key_lock_id(storage_key)},
    )


async def _count_storage_references(
    session: AsyncSession,
    storage_key: str,
    *,
    exclude_document_id: UUID | None = None,
) -> int:
    query = select(func.count(Document.id)).where(Document.storage_key == storage_key)
    if exclude_document_id is not None:
        query = query.where(Document.id != exclude_document_id)
    references = await session.scalar(query)
    return int(references or 0)


async def _delete_unreferenced_object(
    session: AsyncSession, storage_key: str, storage: ObjectStorage
) -> None:
    try:
        await _lock_storage_key(session, storage_key)
        if await _count_storage_references(session, storage_key) == 0:
            storage.delete(storage_key)
    finally:
        await session.rollback()


async def list_documents(
    session: AsyncSession, course: Course, user: User
) -> list[Document]:
    query = select(Document).where(Document.course_id == course.id)
    if user.role is UserRole.STUDENT:
        query = query.where(Document.state == DocumentState.READY)
    documents = await session.scalars(query.order_by(Document.created_at, Document.id))
    return list(documents)


async def get_document(
    session: AsyncSession, course: Course, document_id: UUID
) -> Document:
    document = await session.scalar(
        select(Document).where(
            Document.id == document_id, Document.course_id == course.id
        )
    )
    if document is None:
        raise DocumentNotFoundError("document_not_found")
    return document


async def delete_document(
    session: AsyncSession, document: Document, storage: ObjectStorage
) -> None:
    storage_key = document.storage_key
    object_bytes: bytes | None = None
    cleanup_started = False
    try:
        await _lock_storage_key(session, storage_key)
        remaining_references = await _count_storage_references(
            session,
            storage_key,
            exclude_document_id=document.id,
        )
        if remaining_references == 0:
            object_bytes = storage.get_bytes(storage_key)
            cleanup_started = True
            storage.delete(storage_key)
        await session.delete(document)
        await session.commit()
    except BaseException:
        await session.rollback()
        if cleanup_started and object_bytes is not None:
            await _restore_object_if_referenced(
                session, storage_key, object_bytes, storage
            )
        raise


async def _restore_object_if_referenced(
    session: AsyncSession,
    storage_key: str,
    data: bytes,
    storage: ObjectStorage,
) -> None:
    try:
        await _lock_storage_key(session, storage_key)
        if await _count_storage_references(session, storage_key) > 0:
            storage.restore_bytes(storage_key, data)
    finally:
        await session.rollback()
