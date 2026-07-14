"""Transactional course creation, enrollment, and invite operations."""

import hashlib
import secrets
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.courses.models import (
    Course,
    CourseMembership,
    MembershipStatus,
)
from teaching_learning.courses.policies import ForbiddenError
from teaching_learning.courses.schemas import CourseCreateRequest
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
