"""Transactional identity operations and rotating session families."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.config import get_settings
from teaching_learning.identity.models import RefreshToken, User
from teaching_learning.identity.schemas import LoginRequest, RegistrationRequest
from teaching_learning.identity.security import (
    create_access_token,
    digest_token,
    hash_password,
    new_random_token,
    verify_password,
)

DUMMY_PASSWORD_DIGEST = hash_password("dummy-password-used-only-for-equal-work")


class IdentityConflictError(ValueError):
    """Raised when an email address or username is already registered."""


class InvalidCredentialsError(ValueError):
    """Raised for every invalid login attempt without identity disclosure."""


class RefreshTokenError(ValueError):
    """Raised when a refresh token is absent, expired, revoked, or replayed."""


@dataclass(frozen=True)
class SessionTokens:
    access_token: str
    refresh_token: str


def _access_token(user_id: UUID, now: datetime) -> str:
    settings = get_settings()
    return create_access_token(
        user_id,
        secret=settings.app_secret_key.get_secret_value(),
        expires_at=now + timedelta(minutes=settings.access_token_ttl_minutes),
    )


def issue_access_token(user_id: UUID) -> str:
    """Issue the short-lived access token used by the Android MVP."""

    return _access_token(user_id, datetime.now(UTC))


def _new_refresh_token(
    *, user_id: UUID, family_id: UUID, now: datetime
) -> tuple[RefreshToken, str]:
    settings = get_settings()
    raw_token = new_random_token()
    model = RefreshToken(
        user_id=user_id,
        family_id=family_id,
        token_digest=digest_token(raw_token),
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
    )
    return model, raw_token


async def register_user(session: AsyncSession, request: RegistrationRequest) -> User:
    """Create a role-bound account with a normalized unique identity."""

    from teaching_learning.identity.email_verification import verify_verification_code

    if await session.scalar(select(User.id).where(User.email == request.email)) is not None:
        raise IdentityConflictError("email is already registered")
    if not await verify_verification_code(request.email, request.verification_code):
        raise InvalidCredentialsError("invalid or expired verification code")

    user = User(
        email=request.email,
        username=request.username,
        password_digest=hash_password(request.password),
        role=request.role,
        display_name=request.display_name,
        grade=request.grade,
        learning_level=request.learning_level,
        subject=request.subject,
        teaching_grade=request.teaching_grade,
        teaching_style=request.teaching_style,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise IdentityConflictError(
            "email or username is already registered"
        ) from error
    await session.refresh(user)
    return user


async def authenticate_user(session: AsyncSession, request: LoginRequest) -> User:
    """Authenticate by normalized email or username with uniform failure work."""

    user = await session.scalar(
        select(User).where(
            or_(User.email == request.login, User.username == request.login),
            User.is_active.is_(True),
        )
    )
    digest = user.password_digest if user is not None else DUMMY_PASSWORD_DIGEST
    password_matches = verify_password(request.password, digest)
    if user is None or not password_matches:
        raise InvalidCredentialsError("invalid credentials")
    return user


async def create_session(session: AsyncSession, user: User) -> SessionTokens:
    """Persist a new refresh-token family and issue its access token."""

    now = datetime.now(UTC)
    refresh_model, raw_refresh = _new_refresh_token(
        user_id=user.id, family_id=uuid4(), now=now
    )
    session.add(refresh_model)
    await session.commit()
    return SessionTokens(_access_token(user.id, now), raw_refresh)


async def rotate_session(
    session: AsyncSession, raw_refresh_token: str
) -> SessionTokens:
    """Rotate a refresh token, revoking the whole family on detected replay."""

    now = datetime.now(UTC)
    refresh = await session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_digest == digest_token(raw_refresh_token))
        .with_for_update()
    )
    if refresh is None:
        raise RefreshTokenError("invalid refresh token")
    if refresh.revoked_at is not None:
        await session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == refresh.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await session.commit()
        raise RefreshTokenError("refresh token replay detected")
    if refresh.expires_at <= now:
        refresh.revoked_at = now
        await session.commit()
        raise RefreshTokenError("refresh token expired")

    refresh.revoked_at = now
    replacement, raw_replacement = _new_refresh_token(
        user_id=refresh.user_id, family_id=refresh.family_id, now=now
    )
    session.add(replacement)
    await session.commit()
    return SessionTokens(_access_token(refresh.user_id, now), raw_replacement)


async def revoke_session(session: AsyncSession, raw_refresh_token: str) -> None:
    """Revoke the presented refresh token when it is currently active."""

    refresh = await session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_digest == digest_token(raw_refresh_token)
        )
    )
    if refresh is not None and refresh.revoked_at is None:
        refresh.revoked_at = datetime.now(UTC)
        await session.commit()
