"""Owner-only task detail read-model contracts."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from teaching_learning.approvals.models import (
    Approval,
    ApprovalDecision,
    ContentVersion,
)
from teaching_learning.artifacts.models import Artifact, ArtifactFormat
from teaching_learning.assessments.models import AssessmentAttempt, Task, Weakness
from teaching_learning.db import get_engine, get_sessionmaker
from teaching_learning.identity.models import UserRole
from teaching_learning.main import app
from teaching_learning.tasks.models import TaskDelivery
from tests.factories import create_student_task, register_and_login


@pytest_asyncio.fixture(autouse=True)
async def clean_read_model_tables() -> AsyncIterator[None]:
    async def truncate() -> None:
        async with get_engine().begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE TABLE weaknesses, answers, assessment_attempts, "
                    "task_progress_events, task_deliveries, task_dispatch_outbox, "
                    "resume_outbox_events, audit_events, approvals, artifacts, "
                    "exercises, content_versions, tasks, course_memberships, courses, "
                    "refresh_tokens, users CASCADE"
                )
            )

    await truncate()
    yield
    await truncate()


@pytest.fixture
def student_clients() -> Iterator[tuple[TestClient, TestClient]]:
    with ExitStack() as stack:
        owner = stack.enter_context(TestClient(app))
        stranger = stack.enter_context(TestClient(app))
        register_and_login(owner, identity="read_model_owner")
        register_and_login(stranger, identity="read_model_stranger")
        yield owner, stranger


async def test_waiting_answer_detail_exposes_safe_exercises_and_empty_results(
    student_clients: tuple[TestClient, TestClient],
) -> None:
    owner, stranger = student_clients
    owner_id = UUID(owner.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(
            session, student_id=owner_id, include_subjective=True
        )

    response = owner.get(f"/api/tasks/{task.id}")

    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["version"]["id"] == str(task.version_id)
    assert result["score"] is None
    assert result["artifacts"] == []
    assert len(result["exercises"]) == 2
    assert result["exercises"][0].keys() == {
        "id",
        "exercise_type",
        "prompt",
        "options",
        "knowledge_point",
        "max_score",
    }
    assert all("standard_answer" not in item for item in result["exercises"])
    assert all("rubric" not in item for item in result["exercises"])
    assert stranger.get(f"/api/tasks/{task.id}").status_code == 404
    assert stranger.get(f"/api/tasks/{uuid4()}").status_code == 404
    assert owner.get("/api/tasks").json()[0]["result"] is None


async def test_detail_without_workflow_outputs_has_a_stable_empty_result(
    student_clients: tuple[TestClient, TestClient],
) -> None:
    owner, _ = student_clients
    owner_id = UUID(owner.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = Task(
            student_id=owner_id,
            owner_id=owner_id,
            owner_role=UserRole.STUDENT,
            version_id=None,
            status="queued",
        )
        session.add(task)
        await session.commit()
        task_id = task.id

    response = owner.get(f"/api/tasks/{task_id}")

    assert response.status_code == 200, response.text
    assert response.json()["result"] == {
        "exercises": [],
        "version": None,
        "score": None,
        "artifacts": [],
    }


async def test_task_read_models_redact_private_clone_source_mapping(
    student_clients: tuple[TestClient, TestClient],
) -> None:
    owner, _ = student_clients
    owner_id = UUID(owner.get("/api/auth/me").json()["id"])
    clone_exercise_id = uuid4()
    source_exercise_id = uuid4()
    async with get_sessionmaker()() as session:
        task = await create_student_task(session, student_id=owner_id)
        stored = await session.get(Task, task.id)
        assert stored is not None
        stored.input_snapshot = {
            "homework_id": "public-homework-id",
            "_source_exercise_ids_by_clone": {
                str(clone_exercise_id): str(source_exercise_id)
            },
        }
        await session.commit()

    detail = owner.get(f"/api/tasks/{task.id}")
    listed = owner.get("/api/tasks")

    assert detail.status_code == 200, detail.text
    assert listed.status_code == 200, listed.text
    for response in (detail.json(), listed.json()[0]):
        assert response["input_snapshot"] == {"homework_id": "public-homework-id"}


async def test_waiting_task_exposes_only_its_current_action_capability(
    student_clients: tuple[TestClient, TestClient],
) -> None:
    owner, _ = student_clients
    owner_id = UUID(owner.get("/api/auth/me").json()["id"])
    wrong_question_id = uuid4()
    async with get_sessionmaker()() as session:
        task = await create_student_task(session, student_id=owner_id)
        stored = await session.get(Task, task.id)
        assert stored is not None
        stored.status = "waiting_approval"
        session.add(
            TaskDelivery(
                delivery_id=uuid4(),
                task_id=task.id,
                status="completed",
                result={
                    "status": "waiting_approval",
                    "waiting_reason": "wrong_book_selection_required",
                    "action_context": {"wrong_question_ids": [str(wrong_question_id)]},
                    "checkpoint_secret": "must-not-leak",
                },
                completed_at=datetime.now(UTC),
            )
        )
        await session.commit()

    detail = owner.get(f"/api/tasks/{task.id}").json()
    listed = owner.get("/api/tasks").json()[0]

    for result in (detail, listed):
        assert result["waiting_reason"] == "wrong_book_selection_required"
        assert result["action_context"] == {
            "wrong_question_ids": [str(wrong_question_id)]
        }
        assert "checkpoint_secret" not in result


async def test_legacy_lesson_delivery_infers_approval_capability(
    student_clients: tuple[TestClient, TestClient],
) -> None:
    owner, _ = student_clients
    owner_id = UUID(owner.get("/api/auth/me").json()["id"])
    async with get_sessionmaker()() as session:
        task = await create_student_task(session, student_id=owner_id)
        stored = await session.get(Task, task.id)
        assert stored is not None
        stored.status = "waiting_approval"
        stored.task_type = "student_review"
        session.add(
            TaskDelivery(
                delivery_id=uuid4(),
                task_id=task.id,
                status="completed",
                result={"status": "waiting_approval"},
                completed_at=datetime.now(UTC),
            )
        )
        await session.commit()

    detail = owner.get(f"/api/tasks/{task.id}")

    assert detail.status_code == 200, detail.text
    assert detail.json()["waiting_reason"] == "review_approval_required"


async def test_completed_detail_exposes_current_version_latest_score_and_artifacts(
    student_clients: tuple[TestClient, TestClient],
) -> None:
    owner, _ = student_clients
    owner_id = UUID(owner.get("/api/auth/me").json()["id"])
    now = datetime.now(UTC)
    async with get_sessionmaker()() as session:
        task_dto = await create_student_task(session, student_id=owner_id)
        task = await session.scalar(select(Task).where(Task.id == task_dto.id))
        version = await session.scalar(
            select(ContentVersion).where(ContentVersion.id == task_dto.version_id)
        )
        assert task is not None
        assert version is not None
        task.status = "completed"
        older = AssessmentAttempt(
            task_id=task.id,
            student_id=owner_id,
            round_number=1,
            submitted_at=now - timedelta(minutes=1),
            total_score=Decimal("2.00"),
            total_possible=Decimal("5.00"),
            error_rate=Decimal("0.6000"),
            idempotency_key="older-attempt",
            request_hash="a" * 64,
        )
        latest = AssessmentAttempt(
            task_id=task.id,
            student_id=owner_id,
            round_number=2,
            submitted_at=now,
            total_score=Decimal("4.00"),
            total_possible=Decimal("5.00"),
            error_rate=Decimal("0.2000"),
            idempotency_key="latest-attempt",
            request_hash="b" * 64,
        )
        session.add_all([older, latest])
        await session.flush()
        session.add(
            Weakness(
                attempt_id=latest.id,
                knowledge_point="vectors",
                earned=Decimal("1.00"),
                possible=Decimal("2.00"),
                score_ratio=Decimal("0.50000000000000"),
                remediation="Review vector decomposition.",
            )
        )
        session.add(
            Approval(
                task_id=task.id,
                content_version_id=version.id,
                reviewer_id=owner_id,
                decision=ApprovalDecision.APPROVED,
                feedback=None,
                idempotency_key="approve-version",
                request_hash="c" * 64,
                decided_at=now,
            )
        )
        pdf_id = uuid4()
        markdown_id = uuid4()
        session.add_all(
            [
                Artifact(
                    id=pdf_id,
                    source_version_id=version.id,
                    format=ArtifactFormat.PDF,
                    storage_key="objects/review.pdf",
                    sha256="d" * 64,
                    mime_type="application/pdf",
                    size_bytes=321,
                ),
                Artifact(
                    id=markdown_id,
                    source_version_id=version.id,
                    format=ArtifactFormat.MARKDOWN,
                    storage_key="objects/review.md",
                    sha256="e" * 64,
                    mime_type="text/markdown; charset=utf-8",
                    size_bytes=123,
                ),
            ]
        )
        await session.commit()

    response = owner.get(f"/api/tasks/{task_dto.id}")

    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["version"] == {
        "id": str(version.id),
        "task_id": str(task_dto.id),
        "version_number": 1,
        "content_type": "student_review",
        "content": version.content,
        "parent_version_id": None,
        "created_at": version.created_at.isoformat().replace("+00:00", "Z"),
    }
    assert result["score"] == {
        "total_score": "4.00",
        "total_possible": "5.00",
        "error_rate": "0.2000",
        "weaknesses": [
            {
                "knowledge_point": "vectors",
                "remediation": "Review vector decomposition.",
            }
        ],
    }
    assert result["artifacts"] == [
        {"id": str(markdown_id), "format": "markdown", "size_bytes": 123},
        {"id": str(pdf_id), "format": "pdf", "size_bytes": 321},
    ]
