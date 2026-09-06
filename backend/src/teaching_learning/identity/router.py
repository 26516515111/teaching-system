"""HTTP routes for local registration and rotating cookie sessions."""

from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from sqlalchemy import select

from teaching_learning.config import get_settings
from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.identity.schemas import (
    EmailVerificationRequest,
    EmailVerificationResponse,
    LoginRequest,
    MobileLoginResponse,
    RegistrationRequest,
    UserResponse,
)
from teaching_learning.identity.email_verification import send_verification_code
from teaching_learning.identity.models import User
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
    except InvalidCredentialsError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    return UserResponse.model_validate(user)


@router.post("/send-verification-code", response_model=EmailVerificationResponse)
async def send_email_verification(
    request: EmailVerificationRequest, session: DbSession
) -> EmailVerificationResponse:
    if await session.scalar(select(User.id).where(User.email == request.email)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "email is already registered")
    try:
        ttl = await send_verification_code(request.email)
    except ValueError as error:
        detail = str(error)
        if detail.startswith("verification_code_rate_limited:"):
            retry = int(detail.rsplit(":", 1)[-1])
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail, headers={"Retry-After": str(retry)}) from error
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "email_delivery_failed") from error
    except Exception as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "email_delivery_failed") from error
    return EmailVerificationResponse(retry_after_seconds=max(ttl - get_settings().email_verification_ttl_seconds + get_settings().email_verification_resend_seconds, 1))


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
