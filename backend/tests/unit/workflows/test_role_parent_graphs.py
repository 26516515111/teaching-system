"""Unit coverage for the V2 role-specific workflow parents."""

from __future__ import annotations

from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableLambda

from teaching_learning.workflows.student.self_exercise_graph import (
    SelfExerciseConfig,
    route_exercise_context,
)
from teaching_learning.workflows.student.student_parent_graph import (
    build_student_parent_graph,
)
from teaching_learning.workflows.teacher.lesson_plan_graph import route_search
from teaching_learning.workflows.teacher.teacher_parent_graph import (
    build_teacher_parent_graph,
)


def _teacher_state() -> dict[str, object]:
    return {
        "role": "teacher",
        "task_type": "teacher_prep",
        "authenticated_profile": {"role": "teacher"},
        "task_input": {},
    }


def _student_state() -> dict[str, object]:
    return {
        "role": "student",
        "task_type": "student_review",
        "authenticated_profile": {"role": "student"},
        "task_input": {},
    }


@pytest.mark.asyncio
async def test_teacher_parent_runs_only_selected_lesson_capability() -> None:
    calls: list[str] = []

    graph = build_teacher_parent_graph(
        lesson_plan_graph=RunnableLambda(
            lambda _state: calls.append("lesson") or {"status": "completed"}
        ),
        teacher_exercise_graph=RunnableLambda(
            lambda _state: calls.append("exercise") or {"status": "completed"}
        ),
    )

    result = await graph.ainvoke(_teacher_state())

    assert calls == ["lesson"]
    assert result["final_output"]["status"] == "completed"


@pytest.mark.asyncio
async def test_student_parent_rejects_teacher_context() -> None:
    graph = build_student_parent_graph(
        review_material_graph=RunnableLambda(lambda _state: {}),
        teacher_homework_graph=RunnableLambda(lambda _state: {}),
        self_exercise_graph=RunnableLambda(lambda _state: {}),
    )

    with pytest.raises(ValueError, match="invalid_role_task"):
        await graph.ainvoke(_teacher_state())


def test_lesson_search_requires_explicit_enabled_nonempty_query() -> None:
    assert (
        route_search({"search_enabled": False, "search_query": "vectors"})
        == "lesson_plan"
    )
    assert route_search({"search_enabled": True, "search_query": " "}) == "lesson_plan"
    assert route_search({"search_enabled": True, "search_query": "vectors"}) == "search"


def test_self_exercise_requires_material_or_knowledge_point() -> None:
    with pytest.raises(ValueError, match="exercise_context_required"):
        SelfExerciseConfig()

    config = SelfExerciseConfig(
        knowledge_point_ids=[uuid4()],
        question_types=["objective"],
        question_count=5,
    )
    assert route_exercise_context(config) == "build_context"
