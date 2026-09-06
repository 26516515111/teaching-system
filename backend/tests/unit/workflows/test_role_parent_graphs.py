"""Unit coverage for the V2 role-specific workflow parents."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from teaching_learning.tasks.events import ResumeEnvelope
from teaching_learning.workflows.common.runner import WorkflowRunner
from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from teaching_learning.workflows.student.self_exercise_graph import (
    SelfExerciseConfig,
    route_exercise_context,
)
from teaching_learning.workflows.student.student_parent_graph import (
    build_student_parent_graph,
)
from teaching_learning.workflows.teacher.lesson_plan_graph import (
    build_lesson_plan_graph,
    route_search,
)
from teaching_learning.workflows.teacher.teacher_parent_graph import (
    build_teacher_parent_graph,
)
from tests.workflow_helpers import FakeTeacherMaterialPersistence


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
async def test_teacher_parent_preserves_exercise_generation_options() -> None:
    observed: dict[str, object] = {}

    def capture_exercise(state: dict[str, object]) -> dict[str, object]:
        observed.update(state)
        return {"status": "completed"}

    graph = build_teacher_parent_graph(
        lesson_plan_graph=RunnableLambda(lambda _state: {}),
        teacher_exercise_graph=RunnableLambda(capture_exercise),
    )

    await graph.ainvoke(
        {
            "role": "teacher",
            "task_type": "teacher_exercise",
            "authenticated_profile": {"role": "teacher"},
            "task_input": {},
            "source_type": "course_material",
            "material_ids": [str(uuid4())],
            "question_types": ["objective", "subjective"],
            "difficulty": "hard",
            "question_count": 7,
        }
    )

    assert observed["question_types"] == ["objective", "subjective"]
    assert observed["difficulty"] == "hard"
    assert observed["question_count"] == 7


@pytest.mark.asyncio
async def test_v2_approval_envelope_resumes_embedded_legacy_teacher_graph() -> None:
    task_id = uuid4()
    actor_id = uuid4()
    thread_id = f"teacher-v2-{uuid4()}"
    preparation = build_teacher_preparation_graph(FakeTeacherMaterialPersistence())
    lesson = build_lesson_plan_graph(
        understanding_graph=RunnableLambda(
            lambda _state: {"needs_web_research": False}
        ),
        research_graph=RunnableLambda(lambda _state: {}),
        lesson_plan_graph=preparation,
    )
    graph = build_teacher_parent_graph(
        lesson_plan_graph=lesson,
        teacher_exercise_graph=RunnableLambda(lambda _state: {}),
        checkpointer=InMemorySaver(),
    )
    runner = WorkflowRunner(graph)
    task_input = {
        "task_id": str(task_id),
        "task_type": "teacher_prep",
        "thread_id": thread_id,
        "course_id": str(uuid4()),
        "actor_id": str(actor_id),
        "actor_role": "teacher",
        "topic": "Newton's second law",
        "source_sections": [
            {
                "heading": "Core idea",
                "body": "Force equals mass times acceleration.",
            }
        ],
    }
    waiting = await runner.invoke(
        profile={"id": str(actor_id), "role": "teacher"},
        task_input=task_input,
        thread_id=thread_id,
    )
    waiting_version_id = waiting["version_id"]
    assert isinstance(waiting_version_id, str)
    envelope = ResumeEnvelope(
        event_id=uuid4(),
        kind="approval_decision",
        task_id=task_id,
        version_id=UUID(waiting_version_id),
        payload={"decision": "approved"},
    )

    approved = await runner.resume(
        envelope.v2_workflow_payload(thread_id=thread_id, actor_id=actor_id),
        thread_id=thread_id,
    )

    assert approved["status"] == "approved"
    assert approved["final_output"]["status"] == "approved"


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


@pytest.mark.asyncio
async def test_lesson_plan_loads_only_selected_material_context() -> None:
    material_id = uuid4()
    observed: dict[str, object] = {}

    async def load_context(**kwargs: object) -> list[dict[str, str]]:
        observed.update(kwargs)
        return [{"heading": "讲义 #1", "body": "F 等于 ma。"}]

    def capture_lesson(state: dict[str, object]) -> dict[str, object]:
        observed["lesson_chunks"] = state["course_chunks"]
        return {"status": "completed"}

    graph = build_lesson_plan_graph(
        context_loader=load_context,
        understanding_graph=RunnableLambda(
            lambda state: {
                "course_chunks": state["course_chunks"],
                "needs_web_research": False,
            }
        ),
        research_graph=RunnableLambda(lambda _state: {}),
        lesson_plan_graph=RunnableLambda(capture_lesson),
    )

    await graph.ainvoke(
        {
            "course_id": str(uuid4()),
            "topic": "牛顿第二定律",
            "material_ids": [str(material_id)],
        }
    )

    assert observed["material_ids"] == [material_id]
    assert observed["lesson_chunks"] == [{"text": "F 等于 ma。", "source": "讲义 #1"}]


def test_lesson_plan_graph_starts_at_plan_agent_without_loader_node() -> None:
    graph = build_lesson_plan_graph(
        understanding_graph=RunnableLambda(lambda _state: {}),
        research_graph=RunnableLambda(lambda _state: {}),
        lesson_plan_graph=RunnableLambda(lambda _state: {}),
    )

    nodes = set(graph.get_graph().nodes)
    assert "plan_agent" in nodes
    assert "load_material_context" not in nodes


def test_self_exercise_requires_material_or_knowledge_point() -> None:
    with pytest.raises(ValueError, match="exercise_context_required"):
        SelfExerciseConfig()

    config = SelfExerciseConfig(
        knowledge_point_ids=[uuid4()],
        question_types=["objective"],
        question_count=5,
    )
    assert route_exercise_context(config) == "build_context"
