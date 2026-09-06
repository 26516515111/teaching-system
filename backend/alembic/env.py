"""Alembic migration environment using SQLAlchemy's async engine."""

import asyncio
import os
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

import teaching_learning.approvals.models  # noqa: F401
import teaching_learning.artifacts.models  # noqa: F401
import teaching_learning.assessments.models  # noqa: F401
import teaching_learning.courses.models  # noqa: F401
import teaching_learning.identity.models  # noqa: F401
import teaching_learning.knowledge.models  # noqa: F401
import teaching_learning.memory.models  # noqa: F401
import teaching_learning.tasks.models  # noqa: F401
from teaching_learning.config import Settings
from teaching_learning.db import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def database_url() -> str:
    """Prefer an explicit URL, then host-local settings, then Alembic's fallback."""

    explicit_url = os.environ.get("DATABASE_URL")
    if explicit_url:
        return explicit_url
    local_env = Path(".env.local")
    if local_env.is_file():
        return str(Settings(_env_file=local_env).database_url)
    return config.get_main_option("sqlalchemy.url")


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = database_url()
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
