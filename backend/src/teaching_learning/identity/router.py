"""HTTP routes for local registration and rotating cookie sessions."""

from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status

from teaching_learning.config import get_settings
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.identity.schemas import (
    LoginRequest,
    MobileLoginResponse,
    RegistrationRequest,
    UserResponse,
)
from teaching_learning.identity.security import new_random_token
from teaching_learning.identity.service import (
    IdentityConflictError,
    InvalidCredentialsError,
    RefreshTokenError,
    SessionTokens,
    authenticate_user,
    create_session,
    issue_access_token,
    register_user,
    revoke_session,
    rotate_session,
)
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.problems import get_request_id

router = APIRouter(prefix="/api/auth", tags=["identity"])


def _set_session_cookies(
    response: Response, tokens: SessionTokens, csrf_token: str
) -> None:
    settings = get_settings()
    secure = settings.app_environment != "development"
    response.set_cookie(
        "access_token",
        tokens.access_token,
        max_age=settings.access_token_ttl_minutes * 60,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        "refresh_token",
        tokens.refresh_token,
        max_age=settings.refresh_token_ttl_days * 24 * 60 * 60,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/api/auth",
    )
    response.set_cookie(
        "csrf_token",
        csrf_token,
        max_age=settings.refresh_token_ttl_days * 24 * 60 * 60,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_session_cookies(response: Response) -> None:
    settings = get_settings()
    secure = settings.app_environment != "development"
    response.delete_cookie(
        "access_token", path="/", httponly=True, secure=secure, samesite="lax"
    )
    response.delete_cookie(
        "refresh_token",
        path="/api/auth",
        httponly=True,
        secure=secure,
        samesite="lax",
    )
    response.delete_cookie(
        "csrf_token", path="/", httponly=False, secure=secure, samesite="lax"
    )


@router.post(
    "/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED
)
async def register(request: RegistrationRequest, session: DbSession) -> UserResponse:
    try:
        user = await register_user(session, request)
    except IdentityConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    return UserResponse.model_validate(user)


@router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
async def login(request: LoginRequest, response: Response, session: DbSession) -> None:
    try:
        user = await authenticate_user(session, request)
    except InvalidCredentialsError as error:
        emit_audit_event(
            action="auth.login",
            outcome="failure",
            actor_id=request.login,
            request_id=get_request_id(),
        )
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(error)) from error
    tokens = await create_session(session, user)
    _set_session_cookies(response, tokens, new_random_token())
    emit_audit_event(
        action="auth.login",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
    )


@router.post("/mobile/login", response_model=MobileLoginResponse)
async def mobile_login(
    request: LoginRequest, session: DbSession
) -> MobileLoginResponse:
    try:
        user = await authenticate_user(session, request)
    except InvalidCredentialsError as error:
        emit_audit_event(
            action="auth.mobile_login",
            outcome="failure",
            actor_id=request.login,
            request_id=get_request_id(),
        )
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(error)) from error
    emit_audit_event(
        action="auth.mobile_login",
        outcome="success",
        actor_id=user.id,
        request_id=get_request_id(),
    )
    return MobileLoginResponse(
        access_token=issue_access_token(user.id),
        user=UserResponse.model_validate(user),
    )


@router.post("/refresh", status_code=status.HTTP_204_NO_CONTENT)
async def refresh(
    response: Response,
    session: DbSession,
    csrf_token: CsrfToken,
    refresh_token: Annotated[str | None, Cookie()] = None,
) -> None:
    if refresh_token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token")
    try:
        tokens = await rotate_session(session, refresh_token)
    except RefreshTokenError as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid refresh token"
        ) from error
    _set_session_cookies(response, tokens, csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    session: DbSession,
    csrf_token: CsrfToken,
    refresh_token: Annotated[str | None, Cookie()] = None,
) -> None:
    del csrf_token
    if refresh_token is not None:
        await revoke_session(session, refresh_token)
    _clear_session_cookies(response)


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)
