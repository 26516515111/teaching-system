"""Artifact download authentication smoke tests independent of PostgreSQL."""

from uuid import uuid4

from fastapi.testclient import TestClient

from teaching_learning.main import app


def test_artifact_router_is_registered_and_requires_authentication() -> None:
    response = TestClient(app).get(f"/api/artifacts/{uuid4()}/download")

    assert response.status_code == 401
    assert response.json()["detail"] == "authentication required"
    assert "csrf" not in response.text.lower()
