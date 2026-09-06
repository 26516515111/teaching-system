"""Focused coverage for newly separated V2 capabilities."""

from decimal import Decimal
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableLambda

from teaching_learning.assessments.models import AssessmentAttempt
from teaching_learning.tasks.events import attempt_resume_envelope
from teaching_learning.tasks.schemas import TaskCreateRequest
from teaching_learning.workflows.common.capabilities.retrieval_graph import (
    RetrievalDependencies,
    RetrievalState,
    build_retrieval_graph,
)
from teaching_learning.workflows.common.contracts.events import (
    ApprovalDecisionEnvelope,
    ResumeEvent,
)
from teaching_learning.workflows.common.contracts.exercises import (
    ExerciseDraft,
    PersistedExerciseSet,
)
from teaching_learning.workflows.exercise_generation import (
    DeterministicExerciseGenerator,
)
from teaching_learning.workflows.student.scoring_graph import ScoredAttemptResult
from teaching_learning.workflows.student.self_exercise_graph import SelfExerciseConfig
from teaching_learning.workflows.student.wrong_book_graph import WrongBookState
from teaching_learning.workflows.teacher.exercise_graph import (
    TeacherExerciseState,
    build_teacher_exercise_graph,
)
from teaching_learning.workflows.teacher.teacher_parent_graph import (
    build_teacher_parent_graph,
)


class UnusedEmbeddingProvider:
    dimension = 1

    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise AssertionError(texts)


async def fake_course_retriever(**_: object) -> list[dict[str, str]]:
    return [{"heading": "Lesson 1", "body": "Vector evidence"}]


class RecordingExerciseStore:
    async def persist_generated_set(
        self,
        *,
        task_id: object,
        course_id: object,
        questions: list[ExerciseDraft],
    ) -> PersistedExerciseSet:
        del task_id, course_id
        return PersistedExerciseSet(
            version_id=uuid4(),
            questions=[item.model_copy(update={"id": uuid4()}) for item in questions],
        )


async def exercise_context(**_: object) -> list[dict[str, str]]:
    return [{"heading": "整数加法", "body": "2 加 2 等于 4。"}]


def teacher_exercise_graph():  # type: ignore[no-untyped-def]
    return build_teacher_exercise_graph(
        context_loader=exercise_context,
        question_generator=DeterministicExerciseGenerator(),
        exercise_store=RecordingExerciseStore(),  # type: ignore[arg-type]
    )


def test_course_material_enters_question_agent_without_legacy_nodes() -> None:
    nodes = set(teacher_exercise_graph().get_graph().nodes)
    assert "question_agent" in nodes
    assert "load_material_context" not in nodes
    assert "generate_material_questions" not in nodes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source_type", "extra", "delivery_mode"),
    [
        (
            "image",
            {"image_uri": "data:image/png;base64,AA==", "teacher_answer": "A"},
            "image",
        ),
        (
            "text",
            {"question_text": "2+2?", "teacher_answer": "4"},
            "text",
        ),
        ("course_material", {"material_ids": [uuid4()]}, "structured"),
    ],
)
async def test_teacher_exercise_paths_preserve_selected_source(
    source_type: str, extra: dict[str, object], delivery_mode: str
) -> None:
    graph = teacher_exercise_graph()
    state = TeacherExerciseState(
        task_id=uuid4(),
        course_id=uuid4(),
        actor_id=uuid4(),
        source_type=source_type,
        **extra,
    )

    result = await graph.ainvoke(state)

    assert result["status"] == "waiting_approval"
    assert result["waiting_reason"] == "teacher_confirmation_required"
    assert result["student_delivery_mode"] == delivery_mode


async def test_retrieval_capability_compiles_and_returns_fingerprinted_chunks() -> None:
    graph = build_retrieval_graph(
        RetrievalDependencies(
            session=None,  # type: ignore[arg-type]
            embedding_provider=UnusedEmbeddingProvider(),
            retriever=fake_course_retriever,
        )
    )

    result = await graph.ainvoke(RetrievalState(course_id=uuid4(), query="vectors"))

    assert result["status"] == "completed"
    assert result["retrieved_chunks"] == [
        {"heading": "Lesson 1", "body": "Vector evidence"}
    ]
    assert len(result["fingerprint"]) == 64


def test_task_contract_requires_explicit_search_query() -> None:
    with pytest.raises(ValueError, match="search_query_required"):
        TaskCreateRequest(
            course_id=uuid4(),
            task_type="lesson_plan",
            input={"topic": "Vectors", "search_enabled": True},
        )


def test_legacy_resume_envelope_adapts_to_v2_identity_contract() -> None:
    from teaching_learning.tasks.events import ResumeEnvelope

    event_id = uuid4()
    task_id = uuid4()
    version_id = uuid4()
    actor_id = uuid4()
    envelope = ResumeEnvelope(
        event_id=event_id,
        kind="approval_decision",
        task_id=task_id,
        version_id=version_id,
        payload={"decision": "approved"},
    )

    payload = envelope.v2_workflow_payload(thread_id=" task-thread ", actor_id=actor_id)

    assert payload == {
        "event_id": str(event_id),
        "thread_id": "task-thread",
        "task_id": str(task_id),
        "version_id": str(version_id),
        "event_type": "approval_decision",
        "actor_id": str(actor_id),
        "payload": {"decision": "approved"},
    }
    parsed = ResumeEvent.model_validate(payload)
    assert parsed.matches(
        thread_id="task-thread",
        task_id=task_id,
        version_id=version_id,
        actor_id=actor_id,
        event_type="approval_decision",
        processed_event_ids=[],
    )
    assert not parsed.matches(
        thread_id="task-thread",
        task_id=task_id,
        version_id=version_id,
        actor_id=actor_id,
        event_type="approval_decision",
        processed_event_ids=[event_id],
    )
    assert (
        ApprovalDecisionEnvelope.model_validate(envelope.workflow_payload()).event_id
        == event_id
    )


@pytest.mark.parametrize(
    ("task_input", "error_code"),
    [
        (
            {"source_type": "image", "teacher_answer": "A"},
            "question_image_required",
        ),
        (
            {"source_type": "text", "teacher_answer": "A"},
            "question_text_required",
        ),
        ({"source_type": "course_material"}, "question_types_required"),
    ],
)
def test_teacher_exercise_contract_requires_selected_source_payload(
    task_input: dict[str, object], error_code: str
) -> None:
    with pytest.raises(ValueError, match=error_code):
        TaskCreateRequest(
            course_id=uuid4(),
            task_type="teacher_exercise",
            input=task_input,
        )


def test_teacher_exercise_contract_rejects_material_filename_as_id() -> None:
    with pytest.raises(ValueError, match="uuid_parsing"):
        TaskCreateRequest(
            course_id=uuid4(),
            task_type="teacher_exercise",
            input={
                "source_type": "course_material",
                "material_ids": ["第二章：MDK5安装.pptx"],
            },
        )


def test_self_exercise_contract_and_wrong_book_selection() -> None:
    config = SelfExerciseConfig(
        material_ids=[uuid4()], question_types=["objective"], question_count=3
    )
    assert config.question_count == 3

    wrong_ids = [uuid4(), uuid4()]
    state = WrongBookState(
        actor_id=uuid4(),
        task_id=uuid4(),
        wrong_question_ids=wrong_ids,
        selection="partial",
        selected_wrong_question_ids=[wrong_ids[0]],
    )
    assert state.selected_wrong_question_ids == [wrong_ids[0]]


def test_scored_attempt_result_is_the_workflow_scoring_interface() -> None:
    result = ScoredAttemptResult(
        attempt_id=uuid4(),
        scoring_version=1,
        error_rate="0.25",
        wrong_question_ids=[uuid4()],
    )
    assert result.error_rate == Decimal("0.25")
    assert len(result.wrong_question_ids) == 1


def test_attempt_resume_preserves_legacy_and_v2_scoring_contracts() -> None:
    task_id = uuid4()
    attempt_id = uuid4()
    version_id = uuid4()
    actor_id = uuid4()
    wrong_question_id = uuid4()
    attempt = AssessmentAttempt(
        id=attempt_id,
        task_id=task_id,
        error_rate=Decimal("0.25"),
    )

    envelope = attempt_resume_envelope(
        attempt,
        version_id,
        wrong_question_ids=[wrong_question_id],
    )

    assert envelope.workflow_payload() == {
        "kind": "attempt_scored",
        "event_id": str(attempt_id),
        "task_id": str(task_id),
        "version_id": str(version_id),
        "error_rate": 0.25,
        "evidence": {"attempt_id": str(attempt_id), "source": "server_scoring"},
    }
    v2_payload = envelope.v2_workflow_payload(
        thread_id="task-thread", actor_id=actor_id
    )
    parsed_event = ResumeEvent.model_validate(v2_payload)
    parsed_result = ScoredAttemptResult.model_validate(parsed_event.payload)
    assert parsed_event.event_type == "attempt_scored"
    assert parsed_result.attempt_id == attempt_id
    assert parsed_result.wrong_question_ids == [wrong_question_id]


@pytest.mark.asyncio
async def test_teacher_parent_runs_real_text_exercise_graph() -> None:
    course_id = uuid4()
    actor_id = uuid4()
    graph = build_teacher_parent_graph(
        lesson_plan_graph=RunnableLambda(lambda _state: {"status": "completed"}),
        teacher_exercise_graph=teacher_exercise_graph(),
    )

    result = await graph.ainvoke(
        {
            "role": "teacher",
            "task_type": "teacher_exercise",
            "task_id": str(uuid4()),
            "authenticated_profile": {"role": "teacher"},
            "task_input": {},
            "course_id": str(course_id),
            "actor_id": str(actor_id),
            "source_type": "text",
            "question_text": "2+2?",
            "teacher_answer": "4",
        }
    )

    assert result["status"] == "waiting_approval"
    assert result["waiting_reason"] == "teacher_confirmation_required"
    assert result["student_delivery_mode"] == "text"
