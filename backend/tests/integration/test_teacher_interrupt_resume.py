"""Checkpoint-level teacher graph resume test without database services."""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from teaching_learning.workflows.legacy.teacher_preparation_graph import (
    build_teacher_preparation_graph,
)
from tests.factories import approval_event, teacher_input, thread_config
from tests.unit.workflows.test_teacher_graph import sequence_generator, teacher_content
from tests.workflow_helpers import FakeTeacherMaterialPersistence


async def test_same_thread_resumes_approval_with_new_graph_instance() -> None:
    saver = InMemorySaver()
    persistence = FakeTeacherMaterialPersistence()
    config = thread_config("checkpoint-teacher")
    first_graph = build_teacher_preparation_graph(
        persistence,
        checkpointer=saver,
        generator=sequence_generator([teacher_content()]),
    )
    waiting = await first_graph.ainvoke(teacher_input(), config=config)

    resumed_graph = build_teacher_preparation_graph(
        persistence, checkpointer=saver, generator=sequence_generator([])
    )
    result = await resumed_graph.ainvoke(
        Command(
            resume=approval_event(
                "approved",
                task_id=waiting["task_id"],
                version_id=waiting["version_id"],
            )
        ),
        config=config,
    )

    assert result["status"] == "approved"
    assert result["approved_content"]["title"] == persistence.versions[0].content.title
    assert len(persistence.versions) == 1
