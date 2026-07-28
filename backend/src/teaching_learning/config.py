"""Application settings loaded from the environment."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    Field,
    PositiveFloat,
    PositiveInt,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated configuration shared by the API, workers, and migrations."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_secret_key: SecretStr
    app_environment: Literal["development", "test", "production"] = Field(
        default="development",
        validation_alias=AliasChoices("APP_ENV", "APP_ENVIRONMENT"),
    )
    fake_providers: bool = False
    workflow_architecture_v2: bool = True
    database_url: PostgresDsn
    redis_url: RedisDsn
    queue_recovery_seconds: PositiveFloat = 300.0
    storage_root: Path = Path("storage")
    storage_backend: Literal["local", "s3"] = "local"
    storage_s3_endpoint_url: str | None = None
    storage_s3_bucket: str | None = None
    storage_s3_region: str | None = None
    storage_s3_access_key_id: SecretStr | None = None
    storage_s3_secret_access_key: SecretStr | None = None
    storage_s3_use_tls: bool = True
    storage_s3_use_path_style: bool = False
    storage_s3_connect_timeout_seconds: PositiveFloat = 5.0
    storage_s3_read_timeout_seconds: PositiveFloat = 30.0
    storage_s3_max_pool_connections: PositiveInt = 50
    max_upload_bytes: PositiveInt = 10 * 1024 * 1024
    max_ooxml_members: PositiveInt = 1000
    max_ooxml_uncompressed_bytes: PositiveInt = 100 * 1024 * 1024
    access_token_ttl_minutes: PositiveInt = 15
    refresh_token_ttl_days: PositiveInt = 30
    chat_api_key: SecretStr | None = None
    chat_base_url: str = "https://api.openai.com/v1"
    chat_model: str = "gpt-4.1-mini"
    chat_timeout_seconds: PositiveFloat = 30.0
    chat_max_connections: PositiveInt = 20
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: PositiveInt = 4096
    embedding_send_dimensions: bool = False
    embedding_timeout_seconds: PositiveFloat = 30.0
    embedding_max_connections: PositiveInt = 20
    embedding_max_batch_size: PositiveInt = 64
    embedding_max_input_chars_per_request: PositiveInt = 1_000_000
    embedding_budget_tokens: PositiveInt = 2_000_000
    embedding_budget_window_seconds: PositiveFloat = 3600.0
    embedding_circuit_failure_threshold: PositiveInt = 5
    embedding_circuit_recovery_seconds: PositiveFloat = 60.0
    tavily_api_key: SecretStr | None = None
    tavily_base_url: str = "https://api.tavily.com"
    search_timeout_seconds: PositiveFloat = 15.0
    search_max_connections: PositiveInt = 20
    search_max_results: Annotated[int, Field(ge=1, le=3)] = 3
    frontend_origins: str = (
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:5173,http://127.0.0.1:5173"
    )

    @property
    def trusted_origins(self) -> frozenset[str]:
        """Return explicitly configured browser origins without wildcard matching."""

        return frozenset(
            origin.strip().rstrip("/")
            for origin in self.frontend_origins.split(",")
            if origin.strip()
        )

    @field_validator("app_secret_key")
    @classmethod
    def reject_placeholder(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value() in {"change-me", "secret"}:
            raise ValueError("APP_SECRET_KEY must not be a placeholder")
        return value


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide immutable settings instance."""

    return Settings()
