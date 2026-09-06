"""Reusable black-box checks for the public HTTP API.

The suite starts an isolated host API on a free loopback port and talks to it
only through HTTP.  It intentionally uses the seeded local development data;
set ``BLACKBOX_DATABASE_URL`` to point at another migrated, seeded database.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = (
    "postgresql+psycopg://teaching_learning:teaching_learning@"
    "127.0.0.1:15432/teaching_learning"
)


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@pytest.fixture(scope="session")
def live_api() -> Iterator[tuple[str, TextIO]]:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    environment = os.environ.copy()
    environment.update(
        {
            "APP_ENV": "development",
            "APP_SECRET_KEY": "local-blackbox-test-secret-2026",
            "DATABASE_URL": environment.get(
                "BLACKBOX_DATABASE_URL", DEFAULT_DATABASE_URL
            ),
            "REDIS_URL": environment.get(
                "BLACKBOX_REDIS_URL", "redis://127.0.0.1:6393/0"
            ),
            "FAKE_PROVIDERS": "true",
            "STORAGE_ROOT": str(ROOT / "storage"),
            "PYTHONPATH": os.pathsep.join(
                filter(
                    None,
                    (
                        str(ROOT / "backend" / "src"),
                        environment.get("PYTHONPATH"),
                    ),
                )
            ),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    output = tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "teaching_learning.api_cli",
            "teaching_learning.main:app",
            "--app-dir",
            str(ROOT / "backend" / "src"),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=output,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        for _ in range(60):
            if process.poll() is not None:
                output.seek(0)
                pytest.fail(f"API exited during startup:\n{output.read()}")
            try:
                response = httpx.get(
                    f"{base_url}/api/health", timeout=1, trust_env=False
                )
                if response.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        else:
            pytest.fail("API did not become healthy within 15 seconds")
        yield base_url, output
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        output.close()


def test_health_contract(live_api: tuple[str, TextIO]) -> None:
    base_url, _ = live_api
    response = httpx.get(f"{base_url}/api/health", trust_env=False)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "teaching-learning-api"}


def test_protected_route_rejects_anonymous_access(
    live_api: tuple[str, TextIO],
) -> None:
    base_url, _ = live_api
    response = httpx.get(f"{base_url}/api/courses", trust_env=False)
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("mvp_teacher", "TeacherMvp!2026"),
        ("mvp_student", "StudentMvp!2026"),
    ],
)
def test_seeded_user_can_login(
    live_api: tuple[str, TextIO], username: str, password: str
) -> None:
    base_url, output = live_api
    with httpx.Client(base_url=base_url, trust_env=False, timeout=20) as client:
        response = client.post(
            "/api/auth/login",
            headers={"Origin": base_url},
            json={"login": username, "password": password},
        )
        if response.status_code != 204:
            output.flush()
            output.seek(0)
            pytest.fail(f"{response.status_code} {response.text}\n{output.read()}")
        assert client.cookies.get("access_token")
        assert client.cookies.get("refresh_token")
        assert client.cookies.get("csrf_token")
        assert client.get("/api/auth/me").status_code == 200
