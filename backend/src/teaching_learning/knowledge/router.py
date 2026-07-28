"""Course document upload, listing, and deletion routes."""

from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)

from teaching_learning.config import get_settings
from teaching_learning.courses.policies import ForbiddenError, require_course_teacher
from teaching_learning.courses.service import (
    CourseNotFoundError,
    get_course,
    require_course_view,
)
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.knowledge.schemas import DocumentResponse
from teaching_learning.knowledge.service import (
    DocumentNotFoundError,
    UploadValidationError,
    create_document,
    delete_document,
    get_document,
    list_documents,
    validate_upload,
)
from teaching_learning.providers.runtime import object_storage
from teaching_learning.providers.storage import ObjectStorage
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
