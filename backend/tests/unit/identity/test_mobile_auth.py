from types import SimpleNamespace
from uuid import uuid4

import pytest

from teaching_learning.identity.dependencies import (
    get_current_user,
    require_csrf_token,
)
from teaching_learning.identity.service import issue_access_token


class StubSession:
    def __init__(self, user: object) -> None:
        self.user = user

    async def scalar(self, _statement: object) -> object:
        return self.user


@pytest.mark.asyncio
async def test_bearer_access_token_resolves_protected_user() -> None:
    user = SimpleNamespace(id=uuid4(), is_active=True)
    token = issue_access_token(user.id)

    current_user = await get_current_user(
        StubSession(user),
        access_token=None,
        authorization=f"Bearer {token}",
    )

    assert current_user is user


@pytest.mark.asyncio
async def test_bearer_request_does_not_require_cookie_csrf() -> None:
    result = await require_csrf_token(
        csrf_token=None,
        x_csrf_token=None,
        authorization="Bearer mobile-access-token",
    )

    assert result == "bearer"
