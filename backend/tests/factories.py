"""Backend test factories."""

from uuid import UUID, uuid4, uuid5

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentType, ContentVersion
from teaching_learning.approvals.service import create_content_version
from teaching_learning.assessments.models import Exercise, ExerciseType, Task
from teaching_learning.identity.models import UserRole
from teaching_learning.workflows.common.contracts.schemas import (
    CourseChunk,
    Gap,
    UserSnapshot,
)
from tests.support import CourseDto, TaskDto

ASSESSMENT_NAMESPACE = UUID("f92c7dee-334e-40b5-952f-c1527935c989")
OBJECTIVE_EXERCISE_ID = uuid5(ASSESSMENT_NAMESPACE, "objective")
SUBJECTIVE_EXERCISE_ID = uuid5(ASSESSMENT_NAMESPACE, "subjective")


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


async def create_student_task(
    session: AsyncSession,
    *,
    student_id: UUID,
    status: str = "waiting_answer",
    include_subjective: bool = False,
) -> TaskDto:
    """Persist a minimal assigned task and its complete exercise set."""

    version_id = uuid4()
    task = Task(
        student_id=student_id,
        owner_id=student_id,
        owner_role=UserRole.STUDENT,
        version_id=None,
        status=status,
    )
    session.add(task)
    await session.flush()
    session.add(
        ContentVersion(
            id=version_id,
            task_id=task.id,
            version_number=1,
            content_type=ContentType.STUDENT_REVIEW,
            content={
                "audience": "student",
                "title": "Assessment",
                "sections": [
                    {
                        "heading": "Exercise set",
                        "body": "Server-authored assessment exercises.",
                    }
                ],
            },
        )
    )
    await session.flush()
    task.version_id = version_id
    session.add(
        Exercise(
            id=OBJECTIVE_EXERCISE_ID,
            task_id=task.id,
            version_id=version_id,
            exercise_type=ExerciseType.OBJECTIVE,
            prompt="Which option is correct?",
            options=["A", "B", "C"],
            standard_answer="B",
            rubric=None,
            knowledge_point="vectors",
            max_score=5,
        )
    )
    if include_subjective:
        session.add(
            Exercise(
                id=SUBJECTIVE_EXERCISE_ID,
                task_id=task.id,
                version_id=version_id,
                exercise_type=ExerciseType.SUBJECTIVE,
                prompt="Explain the conclusion.",
                options=None,
                standard_answer=None,
                rubric={
                    "criteria": [
                        {"criterion": "reasoning", "max_score": "3"},
                        {"criterion": "conclusion", "max_score": "2"},
                    ]
                },
                knowledge_point="proof",
                max_score=5,
            )
        )
    await session.commit()
    return TaskDto(
        id=task.id,
        version_id=version_id,
        status=status,
        owner_id=student_id,
        owner_role=UserRole.STUDENT,
    )


async def create_waiting_approval_task(
    session: AsyncSession,
    *,
    owner_id: UUID,
    owner_role: UserRole = UserRole.STUDENT,
    content: dict[str, object] | None = None,
) -> TaskDto:
    """Persist an owned task with one strict current content version."""

    task = Task(
        student_id=owner_id if owner_role is UserRole.STUDENT else None,
        owner_id=owner_id,
        owner_role=owner_role,
        version_id=None,
        status="draft",
    )
    session.add(task)
    await session.commit()
    content_type = (
        ContentType.STUDENT_REVIEW
        if owner_role is UserRole.STUDENT
        else ContentType.TEACHER_MATERIAL
    )
    payload = content or {
        "audience": owner_role.value,
        "title": "Newton's second law",
        "sections": [
            {
                "heading": "Core idea",
                "body": "Force equals mass times acceleration.",
            }
        ],
    }
    version = await create_content_version(
        session,
        task_id=task.id,
        content_type=content_type,
        content=payload,
    )
    return TaskDto(
        id=task.id,
        version_id=version.id,
        status="waiting_approval",
        owner_id=owner_id,
        owner_role=owner_role.value,
    )


def answer_payload(
    *,
    objective_answer: str = "B",
    include_subjective: bool = False,
) -> dict[str, object]:
    """Build an ordered, client-score-free complete attempt payload."""

    answers: list[dict[str, str]] = [
        {"exercise_id": str(OBJECTIVE_EXERCISE_ID), "answer": objective_answer}
    ]
    if include_subjective:
        answers.append(
            {
                "exercise_id": str(SUBJECTIVE_EXERCISE_ID),
                "answer": "Force determines acceleration, so a=2.",
            }
        )
    return {"answers": answers}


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


def student_input(*, task_id: UUID | None = None) -> dict[str, object]:
    """Build checkpoint-safe input for the student review graph."""

    return {
        "task_id": str(task_id or uuid4()),
        "learning_goal": "Understand Newton's second law",
        "source_sections": [
            {"heading": "Core idea", "body": "Force equals mass times acceleration."}
        ],
    }


def teacher_input(*, task_id: UUID | None = None) -> dict[str, object]:
    """Build checkpoint-safe input for the teacher preparation graph."""

    return {
        "task_id": str(task_id or uuid4()),
        "topic": "Newton's second law",
        "source_sections": [
            {"heading": "Core idea", "body": "Force equals mass times acceleration."}
        ],
    }


def scored_attempt(
    error_rate: float,
    *,
    event_id: UUID | None = None,
    task_id: str,
    version_id: str,
) -> dict[str, object]:
    """Build a server-owned scoring resume envelope."""

    return {
        "kind": "attempt_scored",
        "event_id": str(event_id or uuid4()),
        "task_id": task_id,
        "version_id": version_id,
        "error_rate": error_rate,
        "evidence": {"incorrect": ["vectors"], "source": "server_scoring"},
    }


def approval_event(
    decision: str,
    *,
    event_id: UUID | None = None,
    task_id: str,
    version_id: str,
    feedback: str | None = None,
) -> dict[str, object]:
    """Build a persisted approval resume envelope."""

    payload: dict[str, object] = {
        "kind": "approval_decision",
        "event_id": str(event_id or uuid4()),
        "task_id": task_id,
        "version_id": version_id,
        "decision": decision,
    }
    if feedback is not None:
        payload["feedback"] = feedback
    return payload


def thread_config(thread_id: str) -> dict[str, dict[str, str]]:
    return {"configurable": {"thread_id": thread_id}}
