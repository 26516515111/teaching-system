from uuid import uuid4

import pytest

from teaching_learning.courses.models import Course
from teaching_learning.courses.policies import (
    ForbiddenError,
    require_course_teacher,
    require_student,
    require_teacher,
)
from teaching_learning.identity.models import User, UserRole


def make_user(role: UserRole) -> User:
    return User(
        id=uuid4(),
        email=f"{uuid4().hex}@example.test",
        username=f"user_{uuid4().hex[:12]}",
        password_digest="digest",
        role=role,
        display_name="Policy User",
    )


def test_only_owning_teacher_satisfies_course_teacher_policy() -> None:
    owner = make_user(UserRole.TEACHER)
    other_teacher = make_user(UserRole.TEACHER)
    student = make_user(UserRole.STUDENT)
    course = Course(
        teacher_id=owner.id,
        name="Physics",
        subject="Physics",
        grade="Grade 10",
        invite_digest="digest",
    )

    require_course_teacher(course, owner)

    with pytest.raises(ForbiddenError, match="course_teacher_required"):
        require_course_teacher(course, other_teacher)
    with pytest.raises(ForbiddenError, match="course_teacher_required"):
        require_course_teacher(course, student)


def test_only_student_role_satisfies_student_policy() -> None:
    require_student(make_user(UserRole.STUDENT))

    with pytest.raises(ForbiddenError, match="student_required"):
        require_student(make_user(UserRole.TEACHER))


def test_only_teacher_role_satisfies_teacher_policy() -> None:
    require_teacher(make_user(UserRole.TEACHER))

    with pytest.raises(ForbiddenError, match="teacher_required"):
        require_teacher(make_user(UserRole.STUDENT))
