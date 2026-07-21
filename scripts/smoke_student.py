#!/usr/bin/env python3
"""Run the student prototype through the public HTTP API."""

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
    validate_markdown,
    validate_pdf,
)


def request(client: httpx.Client, method: str, path: str, **kwargs: Any) -> Any:
    response = client.request(method, path, **kwargs)
    if response.is_error:
        raise SmokeError(f"{method} {path}: {response.status_code} {response.text}")
    return response


def wait_status(
    client: httpx.Client, task_id: str, wanted: set[str], timeout: float
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    previous = ""
    while time.monotonic() < deadline:
        task = request(client, "GET", f"/api/tasks/{task_id}").json()
        status = task["status"]
        if status != previous:
            print(f"task_id={task_id} thread_id={task['thread_id']} status={status}")
            previous = status
        if status in wanted:
            return task
        if status in {"failed", "needs_attention"}:
            raise SmokeError(f"task_terminal_failure: {task.get('error') or status}")
        time.sleep(0.5)
    raise SmokeError(f"task_timeout waiting for {sorted(wanted)}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--username", default="mvp_student")
    parser.add_argument("--password", default="StudentMvp!2026")
    args = parser.parse_args()
    origin = args.base_url.rstrip("/")
    with httpx.Client(base_url=origin, timeout=20.0, follow_redirects=True) as client:
        request(
            client,
            "POST",
            "/api/auth/login",
            headers={"Origin": origin, "X-Request-ID": "smoke-student-login"},
            json={"login": args.username, "password": args.password},
        )
        courses = request(client, "GET", "/api/courses").json()
        if not courses:
            raise SmokeError("seed_membership_missing")
        course_id = courses[0]["id"]
        created = request(
            client,
            "POST",
            "/api/tasks",
            headers=csrf_headers(client.cookies, origin),
            json={
                "course_id": course_id,
                "task_type": "student_review",
                "input": {
                    "learning_goal": "Review photosynthesis",
                    "source_sections": [
                        {
                            "heading": "Photosynthesis",
                            "body": "Plants use light to make chemical energy.",
                        }
                    ],
                },
            },
        ).json()
        task_id = created["id"]
        waiting_answer = wait_status(client, task_id, {"waiting_answer"}, args.timeout)
        exercises = waiting_answer["result"]["exercises"]
        if not exercises:
            raise SmokeError("exercises_missing")
        answers = []
        for exercise in exercises:
            options = exercise.get("options")
            if not options:
                raise SmokeError("objective_options_missing")
            answers.append({"exercise_id": exercise["id"], "answer": options[0]})
        request(
            client,
            "POST",
            f"/api/tasks/{task_id}/attempts",
            headers={
                **csrf_headers(client.cookies, origin),
                "Idempotency-Key": f"student-answer-{task_id}",
            },
            json={"answers": answers},
        )
        wait_status(client, task_id, {"waiting_approval"}, args.timeout)
        approval = request(client, "GET", f"/api/tasks/{task_id}/approval").json()
        request(
            client,
            "POST",
            f"/api/tasks/{task_id}/approval",
            headers={
                **csrf_headers(client.cookies, origin),
                "Idempotency-Key": f"student-approval-{task_id}",
            },
            json={"version_id": approval["version"]["id"], "decision": "approved"},
        )
        completed = wait_status(client, task_id, {"completed"}, args.timeout)
        by_format = {
            artifact["format"]: artifact
            for artifact in completed["result"]["artifacts"]
        }
        for artifact_format, validator in {
            "markdown": validate_markdown,
            "pdf": validate_pdf,
        }.items():
            artifact = by_format.get(artifact_format)
            if artifact is None:
                raise SmokeError(f"artifact_missing:{artifact_format}")
            payload = request(
                client, "GET", f"/api/artifacts/{artifact['id']}/download"
            ).content
            validator(payload)
            print(f"artifact_id={artifact['id']} format={artifact_format}")
        print(
            f"student_smoke=ok task_id={task_id} "
            f"thread_id={waiting_answer['thread_id']}"
        )


if __name__ == "__main__":
    try:
        main()
    except (SmokeError, httpx.HTTPError, KeyError, ValueError) as error:
        print(f"student_smoke=failed error={error}", file=sys.stderr)
        raise SystemExit(1) from error
