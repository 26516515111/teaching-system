"""Pure course role and ownership authorization policies."""

from teaching_learning.courses.models import Course
from teaching_learning.identity.models import User, UserRole


class ForbiddenError(PermissionError):
    """A stable application authorization failure."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def require_teacher(user: User) -> None:
    if user.role is not UserRole.TEACHER:
        raise ForbiddenError("teacher_required")


def require_student(user: User) -> None:
    if user.role is not UserRole.STUDENT:
        raise ForbiddenError("student_required")


def require_course_teacher(course: Course, user: User) -> None:
    if user.role is not UserRole.TEACHER or course.teacher_id != user.id:
        raise ForbiddenError("course_teacher_required")
