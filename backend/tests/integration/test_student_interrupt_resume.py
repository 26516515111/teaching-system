"""Checkpoint-level student graph resume test without database services."""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from teaching_learning.workflows.legacy.student_review_graph import (
    build_student_review_graph,
)
from tests.factories import scored_attempt, student_input, thread_config
from tests.workflow_helpers import FakeStudentReviewPersistence


async def test_same_thread_resumes_from_answer_checkpoint_with_new_graph_instance() -> (
    None
):
    saver = InMemorySaver()
    persistence = FakeStudentReviewPersistence()
    config = thread_config("checkpoint-student")
    first_graph = build_student_review_graph(persistence, checkpointer=saver)
    waiting = await first_graph.ainvoke(student_input(), config=config)

    resumed_graph = build_student_review_graph(persistence, checkpointer=saver)
    result = await resumed_graph.ainvoke(
        Command(
            resume=scored_attempt(
                0.2,
                task_id=waiting["task_id"],
                version_id=waiting["version_id"],
            )
        ),
        config=config,
    )

    assert result["status"] == "waiting_approval"
    assert result["version_id"] == waiting["version_id"]
    assert len(persistence.versions) == 1
