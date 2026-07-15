"""Backend test factories."""

from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from httpx import Response

from teaching_learning.workflows.schemas import CourseChunk, Gap, UserSnapshot
from tests.support import CourseDto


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


def create_course(
    teacher: TestClient,
    *,
    name: str = "High School Physics",
    subject: str = "Physics",
    grade: str = "Grade 10",
) -> CourseDto:
    """Create a course and return its one-time plaintext invite code."""

    response = teacher.post(
        "/api/courses",
        json={"name": name, "subject": subject, "grade": grade},
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    return CourseDto(id=UUID(payload["id"]), invite_code=payload["invite_code"])


def valid_understanding_state() -> dict[str, object]:
    """Build the smallest representative S3 input."""

    return {
        "learning_goal": "Understand Newton's second law",
        "user_snapshot": UserSnapshot(grade="Grade 10", learning_level="foundation"),
        "course_chunks": [
            CourseChunk(text="Force equals mass times acceleration.", source="p. 2")
        ],
        "current_information_required": False,
    }


def valid_research_state() -> dict[str, object]:
    """Build the smallest representative S5 input."""

    return {
        "gaps": [
            Gap(
                knowledge_point="Current applications",
                reason="Course content is incomplete",
                requires_current_info=True,
            )
        ]
    }
