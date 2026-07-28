"""学生答题模式通过角色父图启动、暂停和恢复的接口测试。"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from teaching_learning.workflows.common.contracts.exercises import (
    ExerciseDraft,
    PersistedExerciseSet,
)
from teaching_learning.workflows.common.runner import WorkflowRunner
from teaching_learning.workflows.student.self_exercise_graph import (
    build_self_exercise_graph,
)
from teaching_learning.workflows.student.student_parent_graph import (
    build_student_parent_graph,
)
from teaching_learning.workflows.student.teacher_homework_graph import (
    build_teacher_homework_graph,
)


class RecordingExerciseStore:
    def __init__(self) -> None:
        self.version_id = uuid4()

    async def prepare_homework_attempt(
        self, *, task_id: UUID, homework_id: UUID, course_id: UUID
    ) -> PersistedExerciseSet | None:
        del task_id, homework_id, course_id
        return PersistedExerciseSet(
            version_id=self.version_id,
            questions=[
                ExerciseDraft(
                    id=uuid4(),
                    exercise_type="objective",
                    prompt="2 + 2 = ?",
                    options=["3", "4"],
                    standard_answer="4",
                    knowledge_point="整数加法",
                    max_score="1",
                )
            ],
        )

    async def persist_generated_set(
        self,
        *,
        task_id: UUID,
        course_id: UUID,
        questions: list[ExerciseDraft],
    ) -> PersistedExerciseSet:
        del task_id, course_id
        return PersistedExerciseSet(
            version_id=self.version_id,
            questions=[
                question.model_copy(update={"id": uuid4()}) for question in questions
            ],
        )


async def course_context(**_: object) -> list[dict[str, str]]:
    return [{"heading": "整数", "body": "2 加 2 等于 4。"}]


async def generate_questions(**_: object) -> list[ExerciseDraft]:
    return [
        ExerciseDraft(
            exercise_type="objective",
            prompt="2 + 2 = ?",
            options=["3", "4"],
            standard_answer="4",
            knowledge_point="整数加法",
            max_score="1",
        )
    ]


async def save_wrong_questions(
    _actor_id: UUID, _task_id: UUID, exercise_ids: list[UUID]
) -> list[UUID]:
    return exercise_ids


def student_runner(store: RecordingExerciseStore) -> WorkflowRunner:
    graph = build_student_parent_graph(
        review_material_graph=RunnableLambda(lambda _state: {"status": "completed"}),
        teacher_homework_graph=build_teacher_homework_graph(
            store, save_wrong_questions
        ),
        self_exercise_graph=build_self_exercise_graph(
            context_loader=course_context,
            question_generator=generate_questions,
            exercise_store=store,
            wrong_question_saver=save_wrong_questions,
        ),
        checkpointer=InMemorySaver(),
    )
    return WorkflowRunner(graph)


@pytest.mark.asyncio
async def test_self_exercise_without_initial_version_reaches_answer_wait() -> None:
    store = RecordingExerciseStore()
    task_id = uuid4()

    result = await student_runner(store).invoke(
        profile={"role": "student", "id": str(uuid4())},
        task_input={
            "task_type": "self_exercise",
            "task_id": str(task_id),
            "thread_id": f"task-{task_id}",
            "course_id": str(uuid4()),
            "actor_id": str(uuid4()),
            "version_id": None,
            "material_ids": [str(uuid4())],
            "knowledge_point_ids": [],
            "question_types": ["objective"],
            "difficulty": "medium",
            "question_count": 1,
        },
        thread_id=f"task-{task_id}",
    )

    assert result["status"] == "waiting_answer"
    assert result["waiting_reason"] == "self_exercise_attempt_required"
    assert result["version_id"] == str(store.version_id)


@pytest.mark.asyncio
async def test_teacher_homework_prepares_own_version_before_answer_wait() -> None:
    store = RecordingExerciseStore()
    task_id = uuid4()

    result = await student_runner(store).invoke(
        profile={"role": "student", "id": str(uuid4())},
        task_input={
            "task_type": "teacher_homework",
            "task_id": str(task_id),
            "thread_id": f"task-{task_id}",
            "course_id": str(uuid4()),
            "actor_id": str(uuid4()),
            "version_id": None,
            "homework_id": str(uuid4()),
        },
        thread_id=f"task-{task_id}",
    )

    assert result["status"] == "waiting_answer"
    assert result["waiting_reason"] == "homework_attempt_required"
    assert result["version_id"] == str(store.version_id)
