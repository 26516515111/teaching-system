"""Real PostgreSQL checkpoint recovery across runner connections."""

import os
from collections.abc import Callable
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableLambda

from teaching_learning.workflows.common.runner import PostgresWorkflowRunner
from teaching_learning.workflows.legacy.parent_graph import build_parent_graph
from teaching_learning.workflows.legacy.student_review_graph import (
    build_student_review_graph,
)
from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from tests.factories import approval_event, scored_attempt
from tests.workflow_helpers import (
    FakeStudentReviewPersistence,
    FakeTeacherMaterialPersistence,
)


def _checkpoint_url() -> str:
    sqlalchemy_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/"
        "teaching_learning_test",
    )
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _profile(role: str) -> dict[str, object]:
    return {
        "user_id": str(uuid4()),
        "role": role,
        "display_name": "Recovery User",
    }


def _task_input(task_type: str) -> dict[str, object]:
    return {
        "task_id": str(uuid4()),
        "task_type": task_type,
        "learning_goal": "Understand Newton's second law",
        "topic": "Newton's second law",
        "source_sections": [
            {"heading": "Core idea", "body": "Force equals mass times acceleration."}
        ],
        "needs_web_research": False,
    }


def _factory(
    student_persistence: FakeStudentReviewPersistence,
    teacher_persistence: FakeTeacherMaterialPersistence,
) -> Callable[[object], object]:
    def build(checkpointer: object):
        return build_parent_graph(
            understanding_graph=RunnableLambda(
                lambda state: {
                    "needs_web_research": state.get("needs_web_research", False)
                }
            ),
            research_graph=RunnableLambda(lambda _state: {}),
            student_graph=build_student_review_graph(student_persistence),
            teacher_graph=build_teacher_preparation_graph(teacher_persistence),
            checkpointer=checkpointer,
        )

    return build


@pytest.mark.asyncio
async def test_student_recovers_in_new_runner_and_duplicate_resume_is_idempotent() -> (
    None
):
    student_persistence = FakeStudentReviewPersistence()
    factory = _factory(student_persistence, FakeTeacherMaterialPersistence())
    thread_id = f"postgres-student-{uuid4()}"

    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as first_runner:
        waiting_answer = await first_runner.invoke(
            profile=_profile("student"),
            task_input=_task_input("student_review"),
            thread_id=thread_id,
        )
    scored = scored_attempt(
        0.1,
        task_id=waiting_answer["task_id"],
        version_id=waiting_answer["version_id"],
    )
    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as second_runner:
        waiting_approval = await second_runner.resume(scored, thread_id=thread_id)
    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as third_runner:
        duplicate = await third_runner.resume(scored, thread_id=thread_id)

    assert waiting_approval["status"] == "waiting_approval"
    assert duplicate["status"] == "waiting_approval"
    assert len(student_persistence.versions) == 1


@pytest.mark.asyncio
async def test_teacher_approval_recovers_in_new_runner_connection() -> None:
    teacher_persistence = FakeTeacherMaterialPersistence()
    factory = _factory(FakeStudentReviewPersistence(), teacher_persistence)
    thread_id = f"postgres-teacher-{uuid4()}"

    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as first_runner:
        waiting = await first_runner.invoke(
            profile=_profile("teacher"),
            task_input=_task_input("teacher_prep"),
            thread_id=thread_id,
        )
    decision = approval_event(
        "approved",
        task_id=waiting["task_id"],
        version_id=waiting["version_id"],
    )
    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as second_runner:
        approved = await second_runner.resume(decision, thread_id=thread_id)

    assert approved["status"] == "approved"
    assert approved["final_output"]["status"] == "approved"
    assert len(teacher_persistence.versions) == 1


@pytest.mark.asyncio
async def test_teacher_rejection_recovers_to_a_new_approval_version() -> None:
    teacher_persistence = FakeTeacherMaterialPersistence()
    factory = _factory(FakeStudentReviewPersistence(), teacher_persistence)
    thread_id = f"postgres-teacher-rejection-{uuid4()}"

    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as first_runner:
        waiting = await first_runner.invoke(
            profile=_profile("teacher"),
            task_input=_task_input("teacher_prep"),
            thread_id=thread_id,
        )
    decision = approval_event(
        "rejected",
        task_id=waiting["task_id"],
        version_id=waiting["version_id"],
        feedback="Add a worked example.",
    )
    async with PostgresWorkflowRunner(_checkpoint_url(), factory) as second_runner:
        revised = await second_runner.resume(decision, thread_id=thread_id)

    assert revised["status"] == "waiting_approval"
    assert revised["version_id"] != waiting["version_id"]
    assert len(teacher_persistence.versions) == 2
