"""Transactional course creation, enrollment, and invite operations."""

import hashlib
import secrets
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import (
    Answer,
    AssessmentAttempt,
    Exercise,
    Task,
    Weakness,
)
from teaching_learning.courses.models import (
    Course,
    CourseMembership,
    MembershipStatus,
)
from teaching_learning.courses.policies import ForbiddenError
from teaching_learning.courses.schemas import (
    CourseAnalyticsResponse,
    CourseCreateRequest,
    CourseKnowledgePointAnalytics,
    CourseStudentAnalytics,
)
from teaching_learning.db import utc_now
from teaching_learning.identity.models import User, UserRole


class CourseNotFoundError(LookupError):
    """Raised when a course or invitation cannot be found."""


@dataclass(frozen=True)
class JoinResult:
    membership: CourseMembership
    created: bool


def invite_digest(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def rotate_invite(course: Course) -> str:
    """Replace a course's invite digest and return its one-time plaintext."""

    plain = secrets.token_urlsafe(24)
    course.invite_digest = invite_digest(plain)
    course.invite_rotated_at = utc_now()
    return plain


async def create_course(
    session: AsyncSession, teacher: User, request: CourseCreateRequest
) -> tuple[Course, str]:
    course = Course(
        teacher_id=teacher.id,
        name=request.name,
        subject=request.subject,
        grade=request.grade,
        invite_digest="",
        invite_rotated_at=utc_now(),
    )
    invite_code = rotate_invite(course)
    session.add(course)
    await session.commit()
    await session.refresh(course)
    return course, invite_code


def _visible_courses_query(user: User) -> Select[tuple[Course]]:
    if user.role is UserRole.TEACHER:
        return select(Course).where(Course.teacher_id == user.id)
    return (
        select(Course)
        .join(CourseMembership)
        .where(
            CourseMembership.student_id == user.id,
            CourseMembership.status == MembershipStatus.ACTIVE,
        )
    )


async def list_visible_courses(session: AsyncSession, user: User) -> list[Course]:
    courses = await session.scalars(_visible_courses_query(user).order_by(Course.name))
    return list(courses)


async def get_course(session: AsyncSession, course_id: UUID) -> Course:
    course = await session.get(Course, course_id)
    if course is None:
        raise CourseNotFoundError("course_not_found")
    return course


async def require_course_view(
    session: AsyncSession, course: Course, user: User
) -> None:
    if user.role is UserRole.TEACHER and course.teacher_id == user.id:
        return
    if user.role is UserRole.STUDENT:
        membership = await session.scalar(
            select(CourseMembership.id).where(
                CourseMembership.course_id == course.id,
                CourseMembership.student_id == user.id,
                CourseMembership.status == MembershipStatus.ACTIVE,
            )
        )
        if membership is not None:
            return
    raise ForbiddenError("course_access_denied")


async def join_course(
    session: AsyncSession, student: User, invite_code: str
) -> JoinResult:
    course = await session.scalar(
        select(Course).where(Course.invite_digest == invite_digest(invite_code))
    )
    if course is None:
        raise CourseNotFoundError("invite_not_found")
    course_id = course.id
    student_id = student.id
    existing = await session.scalar(
        select(CourseMembership).where(
            CourseMembership.course_id == course_id,
            CourseMembership.student_id == student_id,
        )
    )
    if existing is not None:
        if existing.status is not MembershipStatus.ACTIVE:
            existing.status = MembershipStatus.ACTIVE
            await session.commit()
        return JoinResult(existing, False)

    membership = CourseMembership(course_id=course_id, student_id=student_id)
    session.add(membership)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        concurrent_membership = await session.scalar(
            select(CourseMembership).where(
                CourseMembership.course_id == course_id,
                CourseMembership.student_id == student_id,
            )
        )
        if concurrent_membership is None:
            raise
        return JoinResult(concurrent_membership, False)
    await session.refresh(membership)
    return JoinResult(membership, True)


async def rotate_course_invite(session: AsyncSession, course: Course) -> str:
    invite_code = rotate_invite(course)
    await session.commit()
    return invite_code


async def list_course_members(
    session: AsyncSession, course: Course
) -> list[tuple[User, CourseMembership]]:
    rows = await session.execute(
        select(User, CourseMembership)
        .join(CourseMembership, CourseMembership.student_id == User.id)
        .where(
            CourseMembership.course_id == course.id,
            CourseMembership.status == MembershipStatus.ACTIVE,
        )
        .order_by(User.username)
    )
    return list(rows.tuples())


async def get_course_analytics(
    session: AsyncSession, course: Course
) -> CourseAnalyticsResponse:
    member_rows = await list_course_members(session, course)
    if not member_rows:
        return CourseAnalyticsResponse(
            average_score_rate=0.0,
            completion_rate=0.0,
            knowledge_points=[],
            students=[],
        )

    members = {member.id: member for member, _membership in member_rows}
    task_rows = list(
        await session.scalars(
            select(Task).where(
                Task.course_id == course.id,
                Task.student_id.in_(members),
            )
        )
    )
    tasks = {task.id: task for task in task_rows}
    attempts = (
        list(
            await session.scalars(
                select(AssessmentAttempt)
                .where(AssessmentAttempt.task_id.in_(tasks))
                .order_by(
                    AssessmentAttempt.task_id,
                    AssessmentAttempt.round_number.desc(),
                )
            )
        )
        if tasks
        else []
    )
    latest_by_task: dict[UUID, AssessmentAttempt] = {}
    for attempt in attempts:
        latest_by_task.setdefault(attempt.task_id, attempt)

    latest_attempts = list(latest_by_task.values())
    answers = (
        list(
            (
                await session.execute(
                    select(Answer, Exercise.knowledge_point)
                    .join(Exercise, Exercise.id == Answer.exercise_id)
                    .where(
                        Answer.attempt_id.in_(
                            [attempt.id for attempt in latest_attempts]
                        )
                    )
                )
            ).tuples()
        )
        if latest_attempts
        else []
    )
    weakness_rows = (
        list(
            await session.scalars(
                select(Weakness).where(
                    Weakness.attempt_id.in_([attempt.id for attempt in latest_attempts])
                )
            )
        )
        if latest_attempts
        else []
    )

    attempt_by_id = {attempt.id: attempt for attempt in latest_attempts}
    earned_total = sum(
        (attempt.total_score for attempt in latest_attempts), Decimal("0")
    )
    possible_total = sum(
        (attempt.total_possible for attempt in latest_attempts), Decimal("0")
    )
    average_score_rate = float(earned_total / possible_total) if possible_total else 0.0
    completion_rate = len(latest_attempts) / len(tasks) if tasks else 0.0

    knowledge_totals: dict[str, list[Decimal]] = {}
    for answer, knowledge_point in answers:
        totals = knowledge_totals.setdefault(
            knowledge_point, [Decimal("0"), Decimal("0")]
        )
        totals[0] += answer.score
        totals[1] += answer.possible
    knowledge_points = sorted(
        (
            CourseKnowledgePointAnalytics(
                knowledge_point=knowledge_point,
                mastery_rate=float(earned / possible) if possible else 0.0,
            )
            for knowledge_point, (earned, possible) in knowledge_totals.items()
        ),
        key=lambda item: (item.mastery_rate, item.knowledge_point),
    )

    attempts_by_student: dict[UUID, list[AssessmentAttempt]] = {
        student_id: [] for student_id in members
    }
    for attempt in latest_attempts:
        attempts_by_student[attempt.student_id].append(attempt)
    weaknesses_by_student: dict[UUID, dict[str, Decimal]] = {
        student_id: {} for student_id in members
    }
    for weakness in weakness_rows:
        student_id = attempt_by_id[weakness.attempt_id].student_id
        current = weaknesses_by_student[student_id].get(weakness.knowledge_point)
        if current is None or weakness.score_ratio < current:
            weaknesses_by_student[student_id][weakness.knowledge_point] = (
                weakness.score_ratio
            )

    students: list[CourseStudentAnalytics] = []
    for student_id, member in members.items():
        student_attempts = attempts_by_student[student_id]
        student_earned = sum(
            (attempt.total_score for attempt in student_attempts), Decimal("0")
        )
        student_possible = sum(
            (attempt.total_possible for attempt in student_attempts), Decimal("0")
        )
        student_error = sum(
            (attempt.error_rate for attempt in student_attempts), Decimal("0")
        )
        weakness_names = [
            name
            for name, _ratio in sorted(
                weaknesses_by_student[student_id].items(),
                key=lambda item: (item[1], item[0]),
            )
        ]
        students.append(
            CourseStudentAnalytics(
                student_id=student_id,
                display_name=member.display_name,
                average_score_rate=(
                    float(student_earned / student_possible)
                    if student_possible
                    else 0.0
                ),
                error_rate=(
                    float(student_error / len(student_attempts))
                    if student_attempts
                    else 0.0
                ),
                weaknesses=weakness_names,
                last_submitted_at=max(
                    (attempt.submitted_at for attempt in student_attempts),
                    default=None,
                ),
            )
        )
    students.sort(
        key=lambda item: (
            item.average_score_rate,
            item.display_name,
            str(item.student_id),
        )
    )
    return CourseAnalyticsResponse(
        average_score_rate=average_score_rate,
        completion_rate=completion_rate,
        knowledge_points=knowledge_points,
        students=students,
    )
