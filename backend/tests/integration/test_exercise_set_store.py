"""题目集版本、Exercise 和学生作答状态的事务集成测试。"""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.approvals.models import ContentType, ContentVersion
from teaching_learning.assessments.models import Exercise, Task, WrongBookEntry
from teaching_learning.courses.models import Course
from teaching_learning.db import utc_now
from teaching_learning.identity.models import User, UserRole
from teaching_learning.workflows.common.contracts.exercises import ExerciseDraft
from teaching_learning.workflows.exercise_store import SqlExerciseSetStore
from teaching_learning.workflows.wrong_book_store import SqlWrongBookStore


def objective(prompt: str = "2 + 2 = ?") -> ExerciseDraft:
    return ExerciseDraft(
        exercise_type="objective",
        prompt=prompt,
        options=["3", "4"],
        standard_answer="4",
        knowledge_point="整数加法",
        max_score=Decimal("2"),
    )


async def actors_and_course(
    session: AsyncSession,
) -> tuple[User, User, Course]:
    teacher_suffix = uuid4().hex[:12]
    student_suffix = uuid4().hex[:12]
    teacher = User(
        email=f"teacher-{teacher_suffix}@example.test",
        username=f"teacher-{teacher_suffix}",
        password_digest="unused",
        role=UserRole.TEACHER,
        display_name="Teacher",
    )
    student = User(
        email=f"student-{student_suffix}@example.test",
        username=f"student-{student_suffix}",
        password_digest="unused",
        role=UserRole.STUDENT,
        display_name="Student",
    )
    session.add_all([teacher, student])
    await session.flush()
    course = Course(
        teacher_id=teacher.id,
        name="Mathematics",
        subject="Mathematics",
        grade="Grade 4",
        invite_digest=uuid4().hex,
        invite_rotated_at=utc_now(),
    )
    session.add(course)
    await session.flush()
    return teacher, student, course


@pytest.mark.asyncio
async def test_generated_set_atomically_versions_questions_and_answer_wait(
    db_session: AsyncSession,
) -> None:
    _teacher, student, course = await actors_and_course(db_session)
    task = Task(
        student_id=student.id,
        owner_id=student.id,
        owner_role=UserRole.STUDENT,
        course_id=course.id,
        status="running",
        task_type="self_exercise",
    )
    db_session.add(task)
    await db_session.commit()

    result = await SqlExerciseSetStore(db_session).persist_generated_set(
        task_id=task.id,
        course_id=course.id,
        questions=[objective()],
    )

    stored_task = await db_session.get(Task, task.id)
    version = await db_session.get(ContentVersion, result.version_id)
    exercises = list(
        await db_session.scalars(select(Exercise).where(Exercise.task_id == task.id))
    )
    assert stored_task is not None
    assert stored_task.status == "waiting_answer"
    assert stored_task.version_id == result.version_id
    assert version is not None and version.content_type is ContentType.EXERCISE_SET
    assert exercises[0].prompt == "2 + 2 = ?"
    assert result.questions[0].id == exercises[0].id


@pytest.mark.asyncio
async def test_homework_preparation_clones_only_completed_same_course_set(
    db_session: AsyncSession,
) -> None:
    teacher, student, course = await actors_and_course(db_session)
    teacher_task = Task(
        owner_id=teacher.id,
        owner_role=UserRole.TEACHER,
        course_id=course.id,
        status="running",
        task_type="teacher_exercise",
    )
    student_task = Task(
        student_id=student.id,
        owner_id=student.id,
        owner_role=UserRole.STUDENT,
        course_id=course.id,
        status="running",
        task_type="teacher_homework",
    )
    db_session.add_all([teacher_task, student_task])
    await db_session.commit()
    student_task.input_snapshot = {
        "homework_id": str(teacher_task.id),
        "public_key": "keep",
    }
    await db_session.commit()
    store = SqlExerciseSetStore(db_session)
    await store.persist_generated_set(
        task_id=teacher_task.id,
        course_id=course.id,
        questions=[objective("教师发布的题目")],
    )
    unpublished = await store.prepare_homework_attempt(
        task_id=student_task.id,
        homework_id=teacher_task.id,
        course_id=course.id,
    )
    assert unpublished is None

    teacher_task.status = "completed"
    await db_session.commit()
    completed_only = await store.prepare_homework_attempt(
        task_id=student_task.id,
        homework_id=teacher_task.id,
        course_id=course.id,
    )
    assert completed_only is None

    teacher_task.input_snapshot = {"published_at": "2026-08-06T08:00:00+00:00"}
    await db_session.commit()
    prepared = await store.prepare_homework_attempt(
        task_id=student_task.id,
        homework_id=teacher_task.id,
        course_id=course.id,
    )

    assert prepared is not None
    assert prepared.questions[0].prompt == "教师发布的题目"
    assert prepared.questions[0].id is not None
    source_exercise_id = await db_session.scalar(
        select(Exercise.id).where(Exercise.task_id == teacher_task.id)
    )
    stored_student_task = await db_session.get(Task, student_task.id)
    assert source_exercise_id is not None
    assert stored_student_task is not None
    assert prepared.questions[0].id != source_exercise_id
    assert stored_student_task.input_snapshot == {
        "homework_id": str(teacher_task.id),
        "public_key": "keep",
        "_source_exercise_ids_by_clone": {
            str(prepared.questions[0].id): str(source_exercise_id)
        },
    }


@pytest.mark.asyncio
async def test_wrong_book_store_saves_only_current_task_exercises_idempotently(
    db_session: AsyncSession,
) -> None:
    _teacher, student, course = await actors_and_course(db_session)
    task = Task(
        student_id=student.id,
        owner_id=student.id,
        owner_role=UserRole.STUDENT,
        course_id=course.id,
        status="running",
        task_type="self_exercise",
    )
    db_session.add(task)
    await db_session.commit()
    generated = await SqlExerciseSetStore(db_session).persist_generated_set(
        task_id=task.id,
        course_id=course.id,
        questions=[objective()],
    )
    exercise_id = generated.questions[0].id
    assert exercise_id is not None

    store = SqlWrongBookStore(db_session)
    first = await store.save(student.id, task.id, [exercise_id])
    replay = await store.save(student.id, task.id, [exercise_id])

    assert first == replay == [exercise_id]
    entries = list(
        await db_session.scalars(
            select(WrongBookEntry).where(WrongBookEntry.student_id == student.id)
        )
    )
    assert len(entries) == 1
