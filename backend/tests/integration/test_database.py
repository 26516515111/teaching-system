from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import Integer, String, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from teaching_learning.db import Base, UUIDTimestampMixin, get_engine


class SessionProbe(UUIDTimestampMixin, Base):
    __tablename__ = "test_session_probes"

    value: Mapped[str] = mapped_column(String(100))


class UnrelatedMetadataProbe(Base):
    """A metadata sentinel that the session-probe fixture must not create."""

    __tablename__ = "test_unrelated_metadata_probes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)


@pytest_asyncio.fixture(scope="module", autouse=True)
async def session_probe_table() -> None:
    engine = get_engine()
    async with engine.begin() as connection:
        await connection.run_sync(SessionProbe.__table__.create, checkfirst=True)

    yield

    async with engine.begin() as connection:
        await connection.run_sync(SessionProbe.__table__.drop, checkfirst=True)


async def test_database_has_vector_extension(db_session: AsyncSession) -> None:
    enabled = await db_session.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
    )
    assert enabled is True


async def test_probe_fixture_does_not_create_unrelated_metadata(
    db_session: AsyncSession,
) -> None:
    exists = await db_session.scalar(
        text("SELECT to_regclass('public.test_unrelated_metadata_probes') IS NOT NULL")
    )

    assert exists is False


async def test_model_uuid_and_timestamps_are_generated_utc_aware(
    db_session: AsyncSession,
) -> None:
    probe = SessionProbe(value="generated")
    db_session.add(probe)
    await db_session.flush()

    assert isinstance(probe.id, UUID)
    assert isinstance(probe.created_at, datetime)
    assert isinstance(probe.updated_at, datetime)
    assert probe.created_at.tzinfo is UTC
    assert probe.updated_at.tzinfo is UTC


async def test_session_fixture_rolls_back_written_rows(
    db_session: AsyncSession,
) -> None:
    db_session.add(SessionProbe(value="must-not-leak"))
    await db_session.flush()

    count = await db_session.scalar(text("SELECT count(*) FROM test_session_probes"))
    assert count == 1


async def test_session_fixture_does_not_leak_rows(
    db_session: AsyncSession,
) -> None:
    count = await db_session.scalar(text("SELECT count(*) FROM test_session_probes"))
    assert count == 0


def test_migration_upgrade_is_repeatable() -> None:
    config = Config(Path(__file__).parents[2] / "alembic.ini")
    command.upgrade(config, "head")
    command.upgrade(config, "head")
