"""Authenticated streaming of approved artifacts."""

import hashlib
from io import BytesIO
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from teaching_learning.artifacts.models import FORMAT_EXTENSIONS
from teaching_learning.artifacts.service import SqlAlchemyArtifactRepository
from teaching_learning.config import get_settings
from teaching_learning.identity.dependencies import CurrentUser, DbSession
from teaching_learning.providers.runtime import object_storage
from teaching_learning.providers.storage import UnsafeObjectKeyError
from teaching_learning.providers.storage_s3 import S3StorageError
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.problems import get_request_id

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


@router.get("/{artifact_id}/download")
async def download_artifact(
    artifact_id: UUID, current_user: CurrentUser, session: DbSession
) -> StreamingResponse:
    repository = SqlAlchemyArtifactRepository(session)
    artifact = await repository.get_downloadable_artifact(artifact_id, current_user.id)
    if artifact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "artifact_not_found")
    storage = object_storage(get_settings())
    try:
        data = storage.get_bytes(artifact.storage_key)
    except (OSError, S3StorageError, UnsafeObjectKeyError) as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "artifact_storage_unavailable"
        ) from error
    if (
        len(data) != artifact.size_bytes
        or hashlib.sha256(data).hexdigest() != artifact.sha256
    ):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "artifact_storage_unavailable"
        )
    filename = f"artifact-{artifact.id}.{FORMAT_EXTENSIONS[artifact.format]}"
    emit_audit_event(
        action="artifact.download",
        outcome="success",
        actor_id=current_user.id,
        artifact_id=artifact.id,
        request_id=get_request_id(),
    )
    return StreamingResponse(
        BytesIO(data),
        media_type=artifact.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(data)),
            "X-Content-Type-Options": "nosniff",
        },
    )
