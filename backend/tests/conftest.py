"""Pytest configuration and database isolation for backend tests."""

import os
from collections.abc import AsyncIterator

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

os.environ.setdefault("APP_SECRET_KEY", "test-secret-not-for-production")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/"
    "teaching_learning_test",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from teaching_learning.db import get_engine  # noqa: E402


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Yield a session whose writes are discarded after each test."""

    async with get_engine().connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
