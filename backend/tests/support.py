"""Shared test support for the backend."""

from dataclasses import dataclass
from uuid import UUID

from fastapi.testclient import TestClient


@dataclass(frozen=True)
class ApiActors:
    """Authenticated clients used by API authorization tests."""

    teacher: TestClient
    other_teacher: TestClient
    student: TestClient
    other_student: TestClient


@dataclass(frozen=True)
class CourseDto:
    """Identifiers returned when a teacher creates a course in tests."""

    id: UUID
    invite_code: str
