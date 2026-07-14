"""Shared test support for the backend."""

from dataclasses import dataclass

from fastapi.testclient import TestClient


@dataclass(frozen=True)
class ApiActors:
    """Authenticated clients used by API authorization tests."""

    teacher: TestClient
    student: TestClient
    other_student: TestClient
