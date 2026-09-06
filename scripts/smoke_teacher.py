#!/usr/bin/env python3
"""Run the teacher prototype through the public HTTP API."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from teaching_learning.smoke import (  # noqa: E402
    SmokeError,
    csrf_headers,
    validate_docx,
)


def request(client: httpx.Client, method: str, path: str, **kwargs: Any) -> Any:
    response = client.request(method, path, **kwargs)
    if response.is_error:
        raise SmokeError(f"{method} {path}: {response.status_code} {response.text}")
    return response


def approve_until_completed(
    client: httpx.Client, task_id: str, timeout: float, origin: str
) -> dict[str, Any]:
    """Approve every workflow checkpoint while respecting one total timeout."""

    deadline = time.monotonic() + timeout
    previous = ""
    approved_versions: set[str] = set()
    while time.monotonic() < deadline:
        task = request(client, "GET", f"/api/tasks/{task_id}").json()
        status = task["status"]
        if status != previous:
            print(f"task_id={task_id} thread_id={task['thread_id']} status={status}")
            previous = status
        if status == "completed":
            return task
        if status in {"failed", "needs_attention"}:
            raise SmokeError(f"task_terminal_failure: {task.get('error') or status}")
        if status == "waiting_approval":
            approval = request(client, "GET", f"/api/tasks/{task_id}/approval").json()
            version_id = approval["version"]["id"]
            if version_id not in approved_versions:
                print(f"task_id={task_id} approving_version={version_id}")
                request(
                    client,
                    "POST",
                    f"/api/tasks/{task_id}/approval",
                    headers={
                        **csrf_headers(client.cookies, origin),
                        "Idempotency-Key": f"teacher-{task_id}-{version_id}",
                    },
                    json={"version_id": version_id, "decision": "approved"},
                )
                approved_versions.add(version_id)
        time.sleep(0.5)
    raise SmokeError("task_timeout waiting for completed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--username", default="mvp_teacher")
    parser.add_argument("--password", default="TeacherMvp!2026")
    args = parser.parse_args()
    origin = args.base_url.rstrip("/")
    with httpx.Client(
        base_url=origin,
        timeout=20.0,
        follow_redirects=True,
        trust_env=False,
    ) as client:
        request(
            client,
            "POST",
            "/api/auth/login",
            headers={"Origin": origin, "X-Request-ID": "smoke-teacher-login"},
            json={"login": args.username, "password": args.password},
        )
        courses = request(client, "GET", "/api/courses").json()
        if not courses:
            raise SmokeError("seed_course_missing")
        course_id = courses[0]["id"]
        documents = request(client, "GET", f"/api/courses/{course_id}/documents").json()
        if not any(document["state"] == "ready" for document in documents):
            raise SmokeError("ready_document_missing")
        created = request(
            client,
            "POST",
            "/api/tasks",
            headers=csrf_headers(client.cookies, origin),
            json={
                "course_id": course_id,
                "task_type": "lesson_plan",
                "input": {
                    "topic": "Photosynthesis",
                    "source_sections": [
                        {
                            "heading": "Core concept",
                            "body": "Plants convert light energy into chemical energy.",
                        }
                    ],
                },
            },
        ).json()
        task_id = created["id"]
        completed = approve_until_completed(client, task_id, args.timeout, origin)
        artifacts = completed["result"]["artifacts"]
        by_format = {artifact["format"]: artifact for artifact in artifacts}
        for artifact_format, validator in {"docx": validate_docx}.items():
            artifact = by_format.get(artifact_format)
            if artifact is None:
                raise SmokeError(f"artifact_missing:{artifact_format}")
            payload = request(
                client, "GET", f"/api/artifacts/{artifact['id']}/download"
            ).content
            validator(payload)
            print(f"artifact_id={artifact['id']} format={artifact_format}")
        print(f"teacher_smoke=ok task_id={task_id} thread_id={completed['thread_id']}")


if __name__ == "__main__":
    try:
        main()
    except (SmokeError, httpx.HTTPError, KeyError, ValueError) as error:
        print(f"teacher_smoke=failed error={error}", file=sys.stderr)
        raise SystemExit(1) from error
