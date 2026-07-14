"""Backend test factories."""

from uuid import uuid4

from fastapi.testclient import TestClient
from httpx import Response


def register_and_login(
    client: TestClient,
    *,
    role: str = "student",
    identity: str | None = None,
) -> Response:
    """Register a unique API user, log in, and configure its CSRF header."""

    suffix = identity or uuid4().hex[:12]
    username = f"user_{suffix}"
    payload: dict[str, str] = {
        "email": f"{username}@example.test",
        "username": username,
        "password": "Correct-Horse-42",
        "role": role,
        "display_name": "Test User",
    }
    if role == "student":
        payload.update(grade="Grade 10", learning_level="foundation")
    else:
        payload.update(
            subject="Mathematics",
            teaching_grade="Grade 10",
            teaching_style="guided practice",
        )

    registration = client.post("/api/auth/register", json=payload)
    assert registration.status_code == 201, registration.text

    response = client.post(
        "/api/auth/login",
        json={"login": username, "password": "Correct-Horse-42"},
    )
    assert response.status_code == 204, response.text
    csrf_token = client.cookies.get("csrf_token")
    assert csrf_token is not None
    client.headers["X-CSRF-Token"] = csrf_token
    return response
