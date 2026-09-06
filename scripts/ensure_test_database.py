"""Idempotently provision the local PostgreSQL database used by pytest."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from psycopg import connect, sql
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from teaching_learning.config import Settings  # noqa: E402


def main() -> None:
    settings = Settings()
    test_url = make_url(str(settings.database_url))
    application_url = make_url(os.environ["APP_DATABASE_URL"])
    database_name = test_url.database
    if not database_name:
        raise RuntimeError("TEST_DATABASE_URL must include a database name")
    if test_url == application_url or database_name == application_url.database:
        raise RuntimeError(
            "TEST_DATABASE_URL must not point to the application database"
        )

    with connect(
        host=test_url.host,
        port=test_url.port,
        user=test_url.username,
        password=test_url.password,
        dbname="postgres",
        autocommit=True,
    ) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (database_name,)
        ).fetchone()
        if exists is None:
            connection.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
            )
            print(f"created test database: {database_name}")
        else:
            print(f"test database already exists: {database_name}")


if __name__ == "__main__":
    main()
