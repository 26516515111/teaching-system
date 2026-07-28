"""Artifact download boundary tests independent of PostgreSQL."""

from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import teaching_learning.artifacts.router as artifact_router
from teaching_learning.artifacts.models import Artifact, ArtifactFormat
from teaching_learning.db import get_db_session
from teaching_learning.identity.dependencies import get_current_user
from teaching_learning.main import app
from teaching_learning.providers.storage import UnsafeObjectKeyError


def test_artifact_router_is_registered_and_requires_authentication() -> None:
    response = TestClient(app).get(f"/api/artifacts/{uuid4()}/download")

    assert response.status_code == 401
    assert response.json()["detail"] == "authentication required"
    assert "csrf" not in response.text.lower()


class ArtifactSession:
    def __init__(self, artifact: Artifact) -> None:
        self.artifact = artifact

    async def scalar(self, statement: object) -> Artifact:
        del statement
        return self.artifact


class FailingStorage:
    def __init__(self) -> None:
        self.error: Exception = FileNotFoundError("secret-storage-key")

    def get_bytes(self, key: str) -> bytes:
        del key
        raise self.error


@pytest.fixture
def authorized_download_api(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, FailingStorage, Artifact]]:
    actor_id = uuid4()
    artifact = Artifact(
        id=uuid4(),
        source_version_id=uuid4(),
        format=ArtifactFormat.PDF,
        storage_key="objects/secret-storage-key.pdf",
        sha256="a" * 64,
        mime_type="application/pdf",
        size_bytes=1,
    )
    session = ArtifactSession(artifact)
    storage = FailingStorage()

    async def current_user_override() -> SimpleNamespace:
        return SimpleNamespace(id=actor_id)

    async def session_override() -> AsyncIterator[ArtifactSession]:
        yield session

    previous_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_current_user] = current_user_override
    app.dependency_overrides[get_db_session] = session_override
    monkeypatch.setattr(artifact_router, "object_storage", lambda _settings: storage)
    try:
        with TestClient(app) as client:
            yield client, storage, artifact
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


@pytest.mark.parametrize(
    "storage_error",
    [
        FileNotFoundError("secret-storage-key"),
        PermissionError("secret-storage-key"),
        OSError("secret-storage-key"),
        UnsafeObjectKeyError("secret-storage-key"),
    ],
)
def test_expected_storage_read_failures_are_stable_503(
    authorized_download_api: tuple[TestClient, FailingStorage, Artifact],
    storage_error: Exception,
) -> None:
    client, storage, artifact = authorized_download_api
    storage.error = storage_error

    response = client.get(f"/api/artifacts/{artifact.id}/download")

    assert response.status_code == 503
    assert response.json()["detail"] == "artifact_storage_unavailable"
    assert response.json()["code"] == "artifact_storage_unavailable"
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert response.headers["content-type"].startswith("application/problem+json")
    assert "secret-storage-key" not in response.text


def test_unexpected_value_error_is_not_hidden(
    authorized_download_api: tuple[TestClient, FailingStorage, Artifact],
) -> None:
    client, storage, artifact = authorized_download_api
    storage.error = ValueError("renderer programming error")

    with pytest.raises(ValueError, match="programming error"):
        client.get(f"/api/artifacts/{artifact.id}/download")
