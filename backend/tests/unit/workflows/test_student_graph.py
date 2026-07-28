"""Focused behavior tests for the student review subgraph."""

from typing import get_args, get_type_hints
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END
from langgraph.types import Command
from pydantic import ValidationError

from teaching_learning.approvals.models import ContentType
from teaching_learning.workflows.content_models import (
    ContentSection,
    StudentReviewContent,
)
from teaching_learning.workflows.legacy.student_nodes import (
    route_after_approval,
    route_after_scoring,
)
from teaching_learning.workflows.legacy.student_review_graph import (
    build_student_review_graph,
)
from teaching_learning.workflows.legacy.student_state import (
    ApprovalDecisionEnvelope,
    AttemptScoredEnvelope,
)
from tests.factories import (
    approval_event,
    scored_attempt,
    student_input,
    thread_config,
)
from tests.workflow_helpers import FakeStudentReviewPersistence


async def _resume_score(  # type: ignore[no-untyped-def]
    graph, state, rate: float, thread: str
):
    event = scored_attempt(
        rate,
        task_id=state["task_id"],
        version_id=state["version_id"],
    )
    return await graph.ainvoke(Command(resume=event), config=thread_config(thread))


@pytest.mark.parametrize(
    ("error_rate", "rounds", "expected"),
    [(0.3999, 0, "approval"), (0.4, 0, "generate"), (0.9, 2, "needs_attention")],
)
def test_scoring_route_boundary(error_rate: float, rounds: int, expected: str) -> None:
    state = {"error_rate": error_rate, "remediation_round": rounds}
    assert route_after_scoring(state) == expected


def test_approval_route_annotation_does_not_put_end_in_literal() -> None:
    annotation = get_type_hints(route_after_approval)["return"]
    assert END not in get_args(annotation)


def test_resume_envelopes_reject_non_checkpoint_values_and_blank_feedback() -> None:
    common = {
        "event_id": str(uuid4()),
        "task_id": str(uuid4()),
        "version_id": str(uuid4()),
    }
    with pytest.raises(ValidationError):
        AttemptScoredEnvelope.model_validate(
            {
                **common,
                "kind": "attempt_scored",
                "error_rate": 0.2,
                "evidence": {"unsafe": object()},
            }
        )
    with pytest.raises(ValidationError):
        ApprovalDecisionEnvelope.model_validate(
            {
                **common,
                "kind": "approval_decision",
                "decision": "rejected",
                "feedback": "   ",
            }
        )


@pytest.mark.asyncio
async def test_generation_awaits_async_generator_and_persistence() -> None:
    calls: list[str] = []

    async def generator(state):  # type: ignore[no-untyped-def]
        calls.append(f"generate:{state['task_id']}")
        return StudentReviewContent(
            audience="student",
            title="Async review",
            sections=[ContentSection(heading="Async", body="Awaited generator")],
        )

    class AsyncPersistence:
        async def create_version(self, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(f"persist:{kwargs['task_id']}")
            assert kwargs["content_type"] is ContentType.STUDENT_REVIEW
            assert kwargs["content"].title == "Async review"
            return uuid4()

    graph = build_student_review_graph(
        AsyncPersistence(),
        checkpointer=InMemorySaver(),
        generator=generator,
    )

    state = await graph.ainvoke(
        student_input(), config=thread_config("student-async-boundaries")
    )

    assert state["status"] == "waiting_answer"
    assert [item.split(":", maxsplit=1)[0] for item in calls] == [
        "generate",
        "persist",
    ]


@pytest.mark.asyncio
async def test_happy_path_interrupts_for_answer_then_approval() -> None:
    persistence = FakeStudentReviewPersistence()
    graph = build_student_review_graph(persistence, checkpointer=InMemorySaver())
    config = thread_config("student-happy")

    first = await graph.ainvoke(student_input(), config=config)
    assert first["status"] == "waiting_answer"
    second = await _resume_score(graph, first, 0.2, "student-happy")
    assert second["status"] == "waiting_approval"
    final = await graph.ainvoke(
        Command(
            resume=approval_event(
                "approved",
                task_id=second["task_id"],
                version_id=second["version_id"],
            )
        ),
        config=config,
    )

    assert final["status"] == "approved"
    assert final["approved_version_id"] == second["version_id"]
    assert len(persistence.versions) == 1
    assert persistence.versions[0].content_type is ContentType.STUDENT_REVIEW


@pytest.mark.asyncio
async def test_remediation_creates_versions_with_scoring_evidence_and_caps_at_two() -> (
    None
):
    persistence = FakeStudentReviewPersistence()
    graph = build_student_review_graph(persistence, checkpointer=InMemorySaver())
    thread = "student-remediation"
    state = await graph.ainvoke(student_input(), config=thread_config(thread))

    state = await _resume_score(graph, state, 0.8, thread)
    assert state["remediation_round"] == 1
    state = await _resume_score(graph, state, 0.7, thread)
    assert state["remediation_round"] == 2
    state = await _resume_score(graph, state, 0.6, thread)

    assert state["status"] == "needs_attention"
    assert state["remediation_round"] == 2
    assert len(persistence.versions) == 3
    assert persistence.versions[1].evidence == {
        "incorrect": ["vectors"],
        "source": "server_scoring",
    }
    assert persistence.versions[1].parent_version_id == persistence.versions[0].id


@pytest.mark.asyncio
async def test_rejection_feedback_reaches_each_revision_and_third_rejection_caps() -> (
    None
):
    persistence = FakeStudentReviewPersistence()
    graph = build_student_review_graph(persistence, checkpointer=InMemorySaver())
    thread = "student-revisions"
    config = thread_config(thread)
    state = await graph.ainvoke(student_input(), config=config)

    for revision in range(1, 4):
        state = await _resume_score(graph, state, 0.1, thread)
        state = await graph.ainvoke(
            Command(
                resume=approval_event(
                    "rejected",
                    task_id=state["task_id"],
                    version_id=state["version_id"],
                    feedback=f"clarify example {revision}",
                )
            ),
            config=config,
        )

    assert state["status"] == "needs_attention"
    assert state["revision_count"] == 2
    assert len(persistence.versions) == 3
    assert [item.rejection_feedback for item in persistence.versions] == [
        None,
        "clarify example 1",
        "clarify example 2",
    ]
    assert "clarify example 2" in persistence.versions[2].content.sections[-1].body


@pytest.mark.asyncio
async def test_wrong_kind_event_is_not_consumed() -> None:
    persistence = FakeStudentReviewPersistence()
    graph = build_student_review_graph(persistence, checkpointer=InMemorySaver())
    thread = "student-idempotency"
    config = thread_config(thread)
    state = await graph.ainvoke(student_input(), config=config)
    wrong = approval_event(
        "approved", task_id=state["task_id"], version_id=state["version_id"]
    )

    state = await graph.ainvoke(Command(resume=wrong), config=config)
    assert state["status"] == "waiting_answer"
    assert wrong["event_id"] not in state["processed_event_ids"]


@pytest.mark.asyncio
async def test_duplicate_event_id_is_not_consumed_at_same_answer_interrupt() -> None:
    persistence = FakeStudentReviewPersistence()
    graph = build_student_review_graph(persistence, checkpointer=InMemorySaver())
    thread = "student-idempotency"
    config = thread_config(thread)
    attempt_id = uuid4()
    graph_input = student_input()
    graph_input["processed_event_ids"] = [str(attempt_id)]
    state = await graph.ainvoke(graph_input, config=config)
    attempt = scored_attempt(
        0.1,
        event_id=attempt_id,
        task_id=state["task_id"],
        version_id=state["version_id"],
    )
    state = await graph.ainvoke(Command(resume=attempt), config=config)
    assert state["status"] == "waiting_answer"
    assert state["processed_event_ids"].count(str(attempt_id)) == 1
    assert len(persistence.versions) == 1
