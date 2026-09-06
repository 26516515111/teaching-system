"""Course document upload, listing, and deletion routes."""

from functools import lru_cache
from io import BytesIO
from typing import Annotated
from uuid import UUID
from urllib.parse import quote
from pathlib import PurePosixPath

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
import hashlib

from teaching_learning.config import get_settings
from teaching_learning.courses.policies import ForbiddenError, require_course_teacher
from teaching_learning.courses.service import (
    CourseNotFoundError,
    get_course,
    require_course_view,
)
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.knowledge.models import DocumentState
from teaching_learning.knowledge.schemas import DocumentResponse
from teaching_learning.knowledge.service import (
    DocumentNotFoundError,
    IngestionUnavailableError,
    UploadValidationError,
    create_document,
    delete_document,
    get_document,
    ingest_document_sync,
    list_documents,
    validate_upload,
)
from teaching_learning.providers.runtime import embedding_provider, object_storage
from teaching_learning.providers.storage import ObjectStorage, UnsafeObjectKeyError
from teaching_learning.providers.storage_s3 import S3StorageError
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.problems import get_request_id

router = APIRouter(prefix="/api/courses", tags=["documents"])


@lru_cache
def get_object_storage() -> ObjectStorage:
    return object_storage(get_settings())


Storage = Annotated[ObjectStorage, Depends(get_object_storage)]


def _forbidden(error: ForbiddenError) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, error.code)


@router.post("/{course_id}/documents", response_model=DocumentResponse, status_code=201)
async def upload_document(
    course_id: UUID,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
    storage: Storage,
    file: Annotated[UploadFile, File()],
) -> DocumentResponse:
    del csrf_token
    try:
        course = await get_course(session, course_id)
        require_course_teacher(course, user)
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error

    filename = file.filename
    mime_type = file.content_type
    if filename is None or mime_type is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid upload")
    settings = get_settings()
    data = await file.read(settings.max_upload_bytes + 1)
    try:
        validate_upload(filename, mime_type, data, settings)
    except UploadValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error
    document = await create_document(
        session,
        course,
        user,
        filename=filename,
        mime_type=mime_type,
        data=data,
        storage=storage,
    )
    try:
        await ingest_document_sync(
            session,
            document,
            storage=storage,
            embedding_provider=embedding_provider(settings),
        )
    except IngestionUnavailableError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except UploadValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)
        ) from error
    emit_audit_event(
        action="document.upload",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
        details={"course_id": str(course_id), "document_id": str(document.id)},
    )
    return DocumentResponse.model_validate(document)


@router.get("/{course_id}/documents", response_model=list[DocumentResponse])
async def documents(
    course_id: UUID, session: DbSession, user: CurrentUser
) -> list[DocumentResponse]:
    try:
        course = await get_course(session, course_id)
        await require_course_view(session, course, user)
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    rows = await list_documents(session, course, user)
    return [DocumentResponse.model_validate(document) for document in rows]


async def _stream_course_document(
    course_id: UUID,
    document_id: UUID,
    *,
    session: DbSession,
    user: CurrentUser,
    disposition: str,
) -> StreamingResponse:
    try:
        course = await get_course(session, course_id)
        await require_course_view(session, course, user)
        document = await get_document(session, course, document_id)
    except (CourseNotFoundError, DocumentNotFoundError) as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    if document.state is not DocumentState.READY:
        raise HTTPException(status.HTTP_409_CONFLICT, "document_not_ready")
    storage = get_object_storage()
    try:
        data = storage.get_bytes(document.storage_key)
    except (OSError, S3StorageError, UnsafeObjectKeyError) as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "document_storage_unavailable") from error
    if hashlib.sha256(data).hexdigest() != document.content_hash:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "document_storage_unavailable")
    original_filename = document.original_filename.replace('"', "")
    suffix = PurePosixPath(original_filename).suffix
    fallback_filename = f"document-{document.id}{suffix}"
    encoded_filename = quote(original_filename, safe="!#$&+-.^_`|~")
    emit_audit_event(
        action="document.view" if disposition == "inline" else "document.download",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
        details={"course_id": str(course_id), "document_id": str(document_id)},
    )
    return StreamingResponse(
        BytesIO(data),
        media_type=document.mime_type,
        headers={
            "Content-Disposition": (
                f'{disposition}; filename="{fallback_filename}"; '
                f"filename*=UTF-8''{encoded_filename}"
            ),
            "Content-Length": str(len(data)),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{course_id}/documents/{document_id}/view")
async def view_document(
    course_id: UUID, document_id: UUID, session: DbSession, user: CurrentUser
) -> StreamingResponse:
    return await _stream_course_document(
        course_id, document_id, session=session, user=user, disposition="inline"
    )


@router.get("/{course_id}/documents/{document_id}/download")
async def download_document(
    course_id: UUID, document_id: UUID, session: DbSession, user: CurrentUser
) -> StreamingResponse:
    return await _stream_course_document(
        course_id, document_id, session=session, user=user, disposition="attachment"
    )


@router.delete("/{course_id}/documents/{document_id}", status_code=204)
async def remove_document(
    course_id: UUID,
    document_id: UUID,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
    storage: Storage,
) -> Response:
    del csrf_token
    try:
        course = await get_course(session, course_id)
        require_course_teacher(course, user)
        document = await get_document(session, course, document_id)
    except (CourseNotFoundError, DocumentNotFoundError) as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    await delete_document(session, document, storage)
    emit_audit_event(
        action="document.delete",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
        details={"course_id": str(course_id), "document_id": str(document_id)},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
