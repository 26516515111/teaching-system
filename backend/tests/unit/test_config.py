from pathlib import Path

import pytest

from teaching_learning.config import Settings


@pytest.fixture
def valid_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "APP_SECRET_KEY", "a-development-secret-that-is-not-a-placeholder"
    )
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/teaching_learning_test",
    )
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6393/0")


def test_settings_reject_placeholder_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "change-me")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/teaching_learning_test",
    )
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6393/0")

    with pytest.raises(ValueError, match="APP_SECRET_KEY"):
        Settings()


def test_settings_loads_valid_urls_and_default_storage_root(
    valid_settings_env: None,
) -> None:
    settings = Settings()

    assert (
        settings.app_secret_key.get_secret_value()
        == "a-development-secret-that-is-not-a-placeholder"
    )
    assert str(settings.database_url) == (
        "postgresql+psycopg://teaching_learning:teaching_learning@localhost:5432/"
        "teaching_learning_test"
    )
    assert str(settings.redis_url) == "redis://localhost:6393/0"
    assert settings.storage_root == Path("storage")
    assert settings.storage_backend == "local"
    assert settings.embedding_dimension == 4096
    assert settings.queue_recovery_seconds == 300.0
