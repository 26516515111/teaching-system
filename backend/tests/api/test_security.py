"""API security boundary contracts that do not require PostgreSQL."""

from fastapi.testclient import TestClient

from teaching_learning.main import app

PROBLEM_KEYS = {"type", "title", "status", "detail", "code", "request_id"}


def test_untrusted_and_null_origins_are_rejected_for_unsafe_requests() -> None:
    with TestClient(app) as client:
        for origin in ("https://evil.example", "null"):
            response = client.post(
                "/api/auth/logout",
                headers={"Origin": origin},
            )

            assert response.status_code == 403
            assert response.headers["content-type"].startswith(
                "application/problem+json"
            )
            assert PROBLEM_KEYS <= response.json().keys()
            assert response.json()["code"] == "origin_not_allowed"


def test_safe_and_preflight_requests_are_not_rejected_by_origin_check() -> None:
    with TestClient(app) as client:
        get_response = client.get(
            "/api/health", headers={"Origin": "https://evil.example"}
        )
        options_response = client.options(
            "/api/auth/logout",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )

    assert get_response.status_code == 200
    assert options_response.status_code == 200
    assert options_response.headers["Access-Control-Allow-Origin"] == (
        "http://localhost:5173"
    )


def test_missing_csrf_uses_problem_details_and_request_id() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/auth/logout", headers={"X-Request-ID": "demo-request-17"}
        )

    assert response.status_code == 403
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["X-Request-ID"] == "demo-request-17"
    assert response.json() == {
        "type": "about:blank",
        "title": "Forbidden",
        "status": 403,
        "detail": "CSRF validation failed",
        "code": "csrf_validation_failed",
        "request_id": "demo-request-17",
    }


def test_validation_and_unknown_route_use_stable_problem_details() -> None:
    with TestClient(app) as client:
        validation = client.post("/api/auth/register", json={})
        missing = client.get("/api/definitely-missing")

    assert validation.status_code == 422
    assert validation.json()["code"] == "request_validation_error"
    assert PROBLEM_KEYS <= validation.json().keys()
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Not Found"
    assert PROBLEM_KEYS <= missing.json().keys()


def test_invalid_request_ids_are_replaced() -> None:
    with TestClient(app) as client:
        control = client.get("/api/health", headers={"X-Request-ID": "bad\x01id"})
        too_long = client.get("/api/health", headers={"X-Request-ID": "x" * 129})

    for response in (control, too_long):
        request_id = response.headers["X-Request-ID"]
        assert request_id not in {"bad\x01id", "x" * 129}
        assert len(request_id) == 36
