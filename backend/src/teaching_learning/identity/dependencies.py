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
) -> User:
    """Resolve the active user represented by the signed access cookie."""

    if access_token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    try:
        user_id = decode_access_token(
            access_token,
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
) -> str:
    """Enforce a matching double-submit CSRF cookie and request header."""

    if (
        csrf_token is None
        or x_csrf_token is None
        or not hmac.compare_digest(csrf_token, x_csrf_token)
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF validation failed")
    return csrf_token


CsrfToken = Annotated[str, Depends(require_csrf_token)]
