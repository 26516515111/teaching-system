"""Course, invitation, membership, and RBAC HTTP routes."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status

from teaching_learning.courses.policies import (
    ForbiddenError,
    require_course_teacher,
    require_student,
    require_teacher,
)
from teaching_learning.courses.schemas import (
    CourseAnalyticsResponse,
    CourseCreatedResponse,
    CourseCreateRequest,
    CourseMemberResponse,
    CourseResponse,
    InviteResponse,
    JoinCourseRequest,
    MembershipResponse,
)
from teaching_learning.courses.service import (
    CourseNotFoundError,
    create_course,
    get_course,
    get_course_analytics,
    join_course,
    list_course_members,
    list_visible_courses,
    require_course_view,
    rotate_course_invite,
)
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.learning_profiles.schemas import StudentLearningProfile
from teaching_learning.learning_profiles.service import read_student_learning_profile
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.problems import get_request_id

router = APIRouter(prefix="/api/courses", tags=["courses"])


def _forbidden(error: ForbiddenError) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, error.code)


@router.get("", response_model=list[CourseResponse])
async def list_courses(session: DbSession, user: CurrentUser) -> list[CourseResponse]:
    courses = await list_visible_courses(session, user)
    return [CourseResponse.model_validate(course) for course in courses]


@router.post("", response_model=CourseCreatedResponse, status_code=201)
async def create(
    request: CourseCreateRequest,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
) -> CourseCreatedResponse:
    del csrf_token
    try:
        require_teacher(user)
    except ForbiddenError as error:
        raise _forbidden(error) from error
    course, invite_code = await create_course(session, user, request)
    return CourseCreatedResponse(
        **CourseResponse.model_validate(course).model_dump(), invite_code=invite_code
    )


@router.post(
    "/join",
    response_model=MembershipResponse,
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_200_OK: {
            "model": MembershipResponse,
            "description": "Existing membership returned",
        },
        status.HTTP_201_CREATED: {
            "model": MembershipResponse,
            "description": "Membership created",
        },
    },
)
async def join(
    request: JoinCourseRequest,
    response: Response,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
) -> MembershipResponse:
    del csrf_token
    try:
        require_student(user)
        result = await join_course(session, user, request.invite_code)
    except ForbiddenError as error:
        raise _forbidden(error) from error
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    response.status_code = (
        status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
    )
    emit_audit_event(
        action="course.join",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
        details={
            "course_id": str(result.membership.course_id),
            "created": bool(result.created),
        },
    )
    return MembershipResponse.model_validate(result.membership)


@router.get("/{course_id}/analytics", response_model=CourseAnalyticsResponse)
async def analytics(
    course_id: UUID, session: DbSession, user: CurrentUser
) -> CourseAnalyticsResponse:
    try:
        course = await get_course(session, course_id)
        require_course_teacher(course, user)
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    return await get_course_analytics(session, course)


@router.get("/{course_id}", response_model=CourseResponse)
async def detail(
    course_id: UUID, session: DbSession, user: CurrentUser
) -> CourseResponse:
    try:
        course = await get_course(session, course_id)
        await require_course_view(session, course, user)
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    return CourseResponse.model_validate(course)


@router.get("/{course_id}/learning-profile", response_model=StudentLearningProfile)
async def learning_profile(
    course_id: UUID,
    session: DbSession,
    user: CurrentUser,
) -> StudentLearningProfile:
    try:
        require_student(user)
        return await read_student_learning_profile(
            session,
            actor_id=user.id,
            course_id=course_id,
            knowledge_points=[],
        )
    except PermissionError as error:
        raise _forbidden(ForbiddenError(str(error))) from error


@router.post("/{course_id}/invite/rotate", response_model=InviteResponse)
async def rotate(
    course_id: UUID,
    session: DbSession,
    user: CurrentUser,
    csrf_token: CsrfToken,
) -> InviteResponse:
    del csrf_token
    try:
        course = await get_course(session, course_id)
        require_course_teacher(course, user)
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    return InviteResponse(invite_code=await rotate_course_invite(session, course))


@router.get("/{course_id}/members", response_model=list[CourseMemberResponse])
async def members(
    course_id: UUID, session: DbSession, user: CurrentUser
) -> list[CourseMemberResponse]:
    try:
        course = await get_course(session, course_id)
        require_course_teacher(course, user)
    except CourseNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except ForbiddenError as error:
        raise _forbidden(error) from error
    rows = await list_course_members(session, course)
    return [
        CourseMemberResponse(
            id=member.id,
            username=member.username,
            display_name=member.display_name,
            role=member.role,
            joined_at=membership.created_at,
        )
        for member, membership in rows
    ]
