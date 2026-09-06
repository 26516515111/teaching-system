"""HTTP-only memory workflow acceptance check against a running API."""

from __future__ import annotations

import time
from uuid import uuid4

import httpx


BASE = "http://127.0.0.1:18000"
ORIGIN = BASE


def csrf(client: httpx.Client) -> dict[str, str]:
    token = client.cookies.get("csrf_token")
    assert token
    return {"Origin": ORIGIN, "X-CSRF-Token": token}


def register_and_login(role: str, suffix: str) -> httpx.Client:
    client = httpx.Client(base_url=BASE, timeout=30, trust_env=False)
    username = f"memory_{role}_{suffix}"
    password = "Memory-E2E-Password-2026!"
    payload = {
        "email": f"{username}@example.test",
        "username": username,
        "password": password,
        "role": role,
        "display_name": f"Memory E2E {role}",
    }
    if role == "student":
        payload.update({"grade": "高中", "learning_level": "中等"})
    else:
        payload.update({"subject": "生物", "teaching_grade": "高中"})
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 201, response.text
    response = client.post(
        "/api/auth/login", headers={"Origin": ORIGIN}, json={"login": username, "password": password}
    )
    assert response.status_code == 204, response.text
    return client


def wait_completed(client: httpx.Client, task_id: str, approve: bool = True) -> dict:
    deadline = time.monotonic() + 150
    approved: set[str] = set()
    while time.monotonic() < deadline:
        task = client.get(f"/api/tasks/{task_id}").json()
        if task["status"] == "completed":
            return task
        assert task["status"] not in {"failed", "needs_attention"}, task
        if approve and task["status"] == "waiting_approval":
            approval = client.get(f"/api/tasks/{task_id}/approval").json()
            version_id = approval["version"]["id"]
            if version_id not in approved:
                response = client.post(
                    f"/api/tasks/{task_id}/approval",
                    headers={**csrf(client), "Idempotency-Key": f"e2e-{task_id}-{version_id}"},
                    json={"version_id": version_id, "decision": "approved"},
                )
                assert response.status_code in {200, 202}, response.text
                approved.add(version_id)
        time.sleep(0.5)
    raise AssertionError(f"task timeout: {task_id}")


def like(client: httpx.Client, task_id: str) -> None:
    response = client.post(
        f"/api/tasks/{task_id}/feedback",
        headers={**csrf(client), "Idempotency-Key": f"feedback-{task_id}"},
        json={"rating": "positive"},
    )
    assert response.status_code in {201, 200}, response.text


def main() -> None:
    suffix = uuid4().hex[:10]
    teacher = register_and_login("teacher", suffix)
    student = register_and_login("student", suffix)
    try:
        course = teacher.post(
            "/api/courses",
            headers=csrf(teacher),
            json={"name": f"Memory E2E {suffix}", "subject": "生物", "grade": "高中"},
        )
        assert course.status_code == 201, course.text
        course_data = course.json()
        joined = student.post(
            "/api/courses/join", headers=csrf(student), json={"invite_code": course_data["invite_code"]}
        )
        assert joined.status_code in {200, 201}, joined.text
        teacher_task = teacher.post(
            "/api/tasks",
            headers=csrf(teacher),
            json={
                "course_id": course_data["id"],
                "task_type": "lesson_plan",
                "input": {"topic": "光合作用", "source_sections": [{"heading": "核心", "body": "植物利用光能合成有机物。"}]},
            },
        )
        assert teacher_task.status_code in {201, 202}, teacher_task.text
        teacher_result = wait_completed(teacher, teacher_task.json()["id"])
        like(teacher, teacher_result["id"])
        student_task = student.post(
            "/api/tasks",
            headers=csrf(student),
            json={
                "course_id": course_data["id"],
                "task_type": "review_material",
                "input": {"learning_goal": "复习光合作用", "source_sections": [{"heading": "光合作用", "body": "植物利用光能合成有机物。"}]},
            },
        )
        assert student_task.status_code in {201, 202}, student_task.text
        student_result = wait_completed(student, student_task.json()["id"])
        like(student, student_result["id"])
        for label, client in (("teacher", teacher), ("student", student)):
            deadline = time.monotonic() + 60
            profile = {}
            while time.monotonic() < deadline:
                response = client.get("/api/memory/profile")
                assert response.status_code == 200, response.text
                profile = response.json()
                if profile.get("revision", 0) > 0 and profile.get("labels"):
                    break
                time.sleep(1)
            assert profile.get("revision", 0) > 0 and profile.get("labels"), (label, profile)
            print(f"{label}_profile_revision={profile['revision']} labels={len(profile['labels'])}")
    finally:
        teacher.close()
        student.close()


if __name__ == "__main__":
    main()
