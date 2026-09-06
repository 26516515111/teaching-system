"""FastAPI dependencies for authenticated users and CSRF validation."""

import hmac
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.config import get_settings
from teaching_learning.db import get_db_session
from teaching_learning.identity.models import User
from teaching_learning.identity.security import AccessTokenError, decode_access_token

DbSession = Annotated[AsyncSession, Depends(get_db_session)]


async def get_current_user(
    session: DbSession,
    access_token: Annotated[str | None, Cookie()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """Resolve an active user from a Bearer token or the web access cookie."""

    bearer_token = _bearer_token(authorization)
    token = bearer_token if authorization is not None else access_token
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    try:
        user_id = decode_access_token(
            token,
            secret=get_settings().app_secret_key.get_secret_value(),
        )
    except AccessTokenError as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "authentication required"
        ) from error
    user = await session.scalar(
        select(User).where(User.id == user_id, User.is_active.is_(True))
    )
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_csrf_token(
    csrf_token: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """Enforce CSRF for cookies; Bearer requests are not cookie-authenticated."""

    if _bearer_token(authorization) is not None:
        return "bearer"

    if (
        csrf_token is None
        or x_csrf_token is None
        or not hmac.compare_digest(csrf_token, x_csrf_token)
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF validation failed")
    return csrf_token


CsrfToken = Annotated[str, Depends(require_csrf_token)]


def _bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()
