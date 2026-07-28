"""Focused orchestration tests for the Task 13 parent graph."""

import json
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from teaching_learning.workflows.common.runner import WorkflowRunner
from teaching_learning.workflows.legacy.parent_graph import build_parent_graph
from teaching_learning.workflows.legacy.student_review_graph import (
    build_student_review_graph,
)
from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from tests.factories import approval_event, scored_attempt, thread_config
from tests.workflow_helpers import (
    FakeStudentReviewPersistence,
    FakeTeacherMaterialPersistence,
)


def _profile(role: str) -> dict[str, object]:
    return {
        "user_id": str(uuid4()),
        "role": role,
        "display_name": "Workflow User",
        "grade": "Grade 10" if role == "student" else None,
    }


def _parent_input(
    task_type: str,
    *,
    role: str | None = None,
    needs_web_research: bool = False,
) -> dict[str, object]:
    selected_role = role or ("student" if task_type == "student_review" else "teacher")
    task_input: dict[str, object] = {
        "task_id": str(uuid4()),
        "task_type": task_type,
        "learning_goal": "Understand Newton's second law",
        "topic": "Newton's second law",
        "source_sections": [
            {"heading": "Core idea", "body": "Force equals mass times acceleration."}
        ],
    }
    return {
        **task_input,
        "role": selected_role,
        "task_type": task_type,
        "authenticated_profile": _profile(selected_role),
        "task_input": task_input,
        "needs_web_research": needs_web_research,
    }


def _completed_graph(*, research_calls: list[str] | None = None):  # type: ignore[no-untyped-def]
    async def understanding(state):  # type: ignore[no-untyped-def]
        return {"needs_web_research": state.get("needs_web_research", False)}

    async def research(_state):  # type: ignore[no-untyped-def]
        if research_calls is not None:
            research_calls.append("called")
        return {"web_sources": [{"title": "source", "url": "https://example.test"}]}

    async def student(state):  # type: ignore[no-untyped-def]
        return {
            "status": "approved",
            "version_id": state.get("version_id", str(uuid4())),
        }

    async def teacher(state):  # type: ignore[no-untyped-def]
        return {
            "status": "approved",
            "version_id": state.get("version_id", str(uuid4())),
        }

    return build_parent_graph(
        understanding_graph=RunnableLambda(understanding),
        research_graph=RunnableLambda(research),
        student_graph=RunnableLambda(student),
        teacher_graph=RunnableLambda(teacher),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("task_type", "expected_path"),
    [
        ("student_review", ["understanding", "student_review", "final_output"]),
        ("teacher_prep", ["understanding", "teacher_prep", "final_output"]),
    ],
)
async def test_parent_routes_role_task_and_records_final_path(
    task_type: str, expected_path: list[str]
) -> None:
    graph = _completed_graph()

    result = await graph.ainvoke(
        _parent_input(task_type), config=thread_config(f"parent-{task_type}")
    )

    assert result["task_type"] == task_type
    assert result["visited_nodes"] == expected_path
    assert result["final_output"]["status"] == "approved"
    assert result["final_output"]["task_type"] == task_type
    assert "S10" not in result["visited_nodes"]
    assert all("S10" not in name for name in graph.get_graph().nodes)
    json.dumps(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("needs_research", [False, True])
async def test_parent_only_searches_when_understanding_requires_it(
    needs_research: bool,
) -> None:
    calls: list[str] = []
    graph = _completed_graph(research_calls=calls)

    result = await graph.ainvoke(
        _parent_input("student_review", needs_web_research=needs_research),
        config=thread_config(f"parent-research-{needs_research}"),
    )

    assert calls == (["called"] if needs_research else [])
    assert ("web_research" in result["visited_nodes"]) is needs_research


@pytest.mark.asyncio
async def test_parent_forwards_manual_review_feedback_on_terminal_rerun() -> None:
    received: list[str | None] = []

    async def understanding(state):  # type: ignore[no-untyped-def]
        received.append(state.get("manual_review_feedback"))
        return {"needs_web_research": False}

    graph = build_parent_graph(
        understanding_graph=RunnableLambda(understanding),
        research_graph=RunnableLambda(lambda _state: {}),
        student_graph=RunnableLambda(
            lambda _state: {"status": "completed", "version_id": str(uuid4())}
        ),
        teacher_graph=RunnableLambda(
            lambda _state: {"status": "completed", "version_id": str(uuid4())}
        ),
        checkpointer=InMemorySaver(),
    )
    runner = WorkflowRunner(graph)
    invocation = _parent_input("teacher_prep")
    await runner.invoke(
        profile=invocation["authenticated_profile"],  # type: ignore[arg-type]
        task_input=invocation["task_input"],  # type: ignore[arg-type]
        thread_id="parent-terminal-rerun",
    )
    task_input = dict(invocation["task_input"])  # type: ignore[arg-type]
    task_input["manual_review_feedback"] = "Keep every equation and retry."

    await runner.invoke(
        profile=invocation["authenticated_profile"],  # type: ignore[arg-type]
        task_input=task_input,
        thread_id="parent-terminal-rerun",
    )

    assert received == [None, "Keep every equation and retry."]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "task_type"),
    [
        ("student", "teacher_prep"),
        ("teacher", "student_review"),
        ("administrator", "student_review"),
        ("student", "unknown"),
    ],
)
async def test_parent_rejects_illegal_role_task_combinations(
    role: str, task_type: str
) -> None:
    graph = _completed_graph()

    with pytest.raises(ValueError, match="invalid_role_task"):
        await graph.ainvoke(
            _parent_input(task_type, role=role),
            config=thread_config(f"parent-invalid-{role}-{task_type}"),
        )


@pytest.mark.asyncio
async def test_parent_in_memory_checkpoint_resumes_student_interrupt() -> None:
    student_persistence = FakeStudentReviewPersistence()
    graph = build_parent_graph(
        understanding_graph=RunnableLambda(
            lambda _state: {"needs_web_research": False}
        ),
        research_graph=RunnableLambda(lambda _state: {}),
        student_graph=build_student_review_graph(student_persistence),
        teacher_graph=build_teacher_preparation_graph(FakeTeacherMaterialPersistence()),
        checkpointer=InMemorySaver(),
    )
    runner = WorkflowRunner(graph)
    invocation = _parent_input("student_review")

    waiting_answer = await runner.invoke(
        profile=invocation["authenticated_profile"],  # type: ignore[arg-type]
        task_input=invocation["task_input"],  # type: ignore[arg-type]
        thread_id="parent-memory-student",
    )
    assert waiting_answer["status"] == "waiting_answer"
    assert waiting_answer["waiting_reason"] == "answer_required"
    json.dumps(waiting_answer)
    waiting_approval = await runner.resume(
        scored_attempt(
            0.1,
            task_id=waiting_answer["task_id"],
            version_id=waiting_answer["version_id"],
        ),
        thread_id="parent-memory-student",
    )
    assert waiting_approval["status"] == "waiting_approval"
    assert waiting_approval["waiting_reason"] == "approval_required"
    assert len(student_persistence.versions) == 1


@pytest.mark.asyncio
async def test_parent_in_memory_checkpoint_resumes_teacher_approval() -> None:
    teacher_persistence = FakeTeacherMaterialPersistence()
    graph = build_parent_graph(
        understanding_graph=RunnableLambda(
            lambda _state: {"needs_web_research": False}
        ),
        research_graph=RunnableLambda(lambda _state: {}),
        student_graph=build_student_review_graph(FakeStudentReviewPersistence()),
        teacher_graph=build_teacher_preparation_graph(teacher_persistence),
        checkpointer=InMemorySaver(),
    )
    runner = WorkflowRunner(graph)
    invocation = _parent_input("teacher_prep")

    waiting = await runner.invoke(
        profile=invocation["authenticated_profile"],  # type: ignore[arg-type]
        task_input=invocation["task_input"],  # type: ignore[arg-type]
        thread_id="parent-memory-teacher",
    )
    approved = await runner.resume(
        approval_event(
            "approved",
            task_id=waiting["task_id"],
            version_id=waiting["version_id"],
        ),
        thread_id="parent-memory-teacher",
    )

    assert approved["status"] == "approved"
    assert approved["final_output"]["status"] == "approved"
    assert len(teacher_persistence.versions) == 1
