from collections.abc import AsyncIterator, Iterator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text

from teaching_learning.db import get_engine
from teaching_learning.identity.security import digest_token
from teaching_learning.main import app
from tests.factories import register_and_login


@pytest_asyncio.fixture(autouse=True)
async def clean_identity_tables() -> AsyncIterator[None]:
    """Keep committed API writes isolated while identity tables exist."""

    async def truncate_if_migrated() -> None:
        async with get_engine().begin() as connection:
            identity_ready = await connection.scalar(
                text("SELECT to_regclass('public.refresh_tokens') IS NOT NULL")
            )
            if identity_ready:
                await connection.execute(
                    text("TRUNCATE TABLE refresh_tokens, users CASCADE")
                )

    await truncate_if_migrated()
    yield
    await truncate_if_migrated()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def test_register_login_and_me(client: TestClient) -> None:
    registration = client.post(
        "/api/auth/register",
        json={
            "email": "student@example.test",
            "username": "student1",
            "password": "Correct-Horse-42",
            "role": "student",
            "display_name": "学生一",
            "grade": "高一",
            "learning_level": "基础",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["role"] == "student"

    login = client.post(
        "/api/auth/login",
        json={"login": "student1", "password": "Correct-Horse-42"},
    )
    assert login.status_code == 204
    assert client.get("/api/auth/me").json()["email"] == "student@example.test"


def test_mobile_login_returns_bearer_for_protected_requests(
    client: TestClient,
) -> None:
    registration = {
        "email": "mobile_teacher@example.test",
        "username": "mobile_teacher",
        "password": "Correct-Horse-42",
        "role": "teacher",
        "display_name": "移动教师",
        "subject": "数学",
    }
    assert client.post("/api/auth/register", json=registration).status_code == 201

    response = client.post(
        "/api/auth/mobile/login",
        json={"login": "mobile_teacher", "password": "Correct-Horse-42"},
    )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    token = response.json()["access_token"]
    client.cookies.clear()
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "mobile_teacher"


def test_duplicate_identity_returns_conflict(client: TestClient) -> None:
    payload = {
        "email": "duplicate@example.test",
        "username": "duplicate1",
        "password": "Correct-Horse-42",
        "role": "student",
        "display_name": "Duplicate",
    }
    assert client.post("/api/auth/register", json=payload).status_code == 201

    duplicate = client.post("/api/auth/register", json=payload)

    assert duplicate.status_code == 409


def test_unknown_user_and_wrong_password_share_response(client: TestClient) -> None:
    register_and_login(client, identity="known_user")

    unknown = client.post(
        "/api/auth/login",
        json={"login": "missing_user", "password": "wrong-password"},
    )
    wrong_password = client.post(
        "/api/auth/login",
        json={"login": "known_user", "password": "wrong-password"},
    )

    assert unknown.status_code == wrong_password.status_code == 401
    # Problem Details carry a random per-request request_id (Task 17); the
    # anti-enumeration contract only requires identical observable content.
    unknown_body = {k: v for k, v in unknown.json().items() if k != "request_id"}
    wrong_body = {k: v for k, v in wrong_password.json().items() if k != "request_id"}
    assert unknown_body == wrong_body


def test_replayed_refresh_token_revokes_family(client: TestClient) -> None:
    register_and_login(client, identity="refresh_user")
    old_refresh = client.cookies.get("refresh_token")
    assert old_refresh is not None

    assert client.post("/api/auth/refresh").status_code == 204
    new_refresh = client.cookies.get("refresh_token")
    assert new_refresh is not None and new_refresh != old_refresh

    client.cookies.set("refresh_token", old_refresh)
    assert client.post("/api/auth/refresh").status_code == 401

    client.cookies.set("refresh_token", new_refresh)
    assert client.post("/api/auth/refresh").status_code == 401


async def test_refresh_token_is_only_persisted_as_digest(client: TestClient) -> None:
    register_and_login(client, identity="digest_user")
    raw_refresh = client.cookies.get("refresh_token")
    assert raw_refresh is not None

    async with get_engine().connect() as connection:
        stored_digest = await connection.scalar(
            text("SELECT token_digest FROM refresh_tokens")
        )

    assert stored_digest == digest_token(raw_refresh)
    assert stored_digest != raw_refresh


def test_logout_requires_matching_csrf_token(client: TestClient) -> None:
    register_and_login(client, identity="csrf_user")
    csrf_token = client.cookies.get("csrf_token")
    assert csrf_token is not None
    del client.headers["X-CSRF-Token"]

    assert client.post("/api/auth/logout").status_code == 403

    client.headers["X-CSRF-Token"] = csrf_token
    assert client.post("/api/auth/logout").status_code == 204
    assert client.cookies.get("access_token") is None
    assert client.cookies.get("refresh_token") is None


def test_login_sets_http_only_same_site_cookies(client: TestClient) -> None:
    response = register_and_login(client, identity="cookie_user")
    cookie_headers = response.headers.get_list("set-cookie")

    access_cookie = next(
        header for header in cookie_headers if header.startswith("access_token=")
    )
    refresh_cookie = next(
        header for header in cookie_headers if header.startswith("refresh_token=")
    )
    csrf_cookie = next(
        header for header in cookie_headers if header.startswith("csrf_token=")
    )
    assert "HttpOnly" in access_cookie and "SameSite=lax" in access_cookie
    assert "HttpOnly" in refresh_cookie and "SameSite=lax" in refresh_cookie
    assert "HttpOnly" not in csrf_cookie and "SameSite=lax" in csrf_cookie
