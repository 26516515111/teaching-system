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

    model_config = SettingsConfigDict(env_file=(".env", ".env.local"), extra="ignore")

    app_secret_key: SecretStr
    app_environment: Literal["development", "test", "production"] = Field(
        default="development",
        validation_alias=AliasChoices("APP_ENV", "APP_ENVIRONMENT"),
    )
    fake_providers: bool = False
    workflow_architecture_v2: bool = True
    memory_enabled: bool = False
    # Episodic recall is part of the memory feature.  Keeping this disabled by
    # default made the system appear to "forget" completed tasks even when
    # MEMORY_ENABLED was on: only the semantic profile was loaded, while prior
    # episodes were never searched or passed to the workflow.
    memory_episode_retrieval_enabled: bool = True
    memory_episode_top_k: Annotated[int, Field(ge=1, le=10)] = 3
    memory_episode_relevance_threshold: Annotated[float, Field(ge=0, le=1)] = 0.72
    memory_context_max_chars: PositiveInt = 16_384
    memory_profile_max_weight_delta: Annotated[float, Field(gt=0, le=0.1)] = 0.05
    memory_profile_initial_confidence: Annotated[float, Field(gt=0, le=1)] = 0.55
    database_url: PostgresDsn
    redis_url: RedisDsn
    email_delivery: Literal["console", "smtp"] = "console"
    email_from: str = "no-reply@example.com"
    email_smtp_host: str = "smtp.fastmail.com"
    email_smtp_port: PositiveInt = 587
    email_smtp_username: str | None = None
    email_smtp_password: SecretStr | None = None
    email_smtp_starttls: bool = True
    email_verification_ttl_seconds: PositiveInt = 180
    email_verification_resend_seconds: PositiveInt = 60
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
    max_upload_bytes: PositiveInt = 50 * 1024 * 1024
    max_ooxml_members: PositiveInt = 1000
    max_ooxml_uncompressed_bytes: PositiveInt = 250 * 1024 * 1024
    ingestion_chunk_size: PositiveInt = 2400
    ingestion_chunk_overlap: PositiveInt = 300
    ingestion_max_extracted_characters: PositiveInt = 8_000_000
    access_token_ttl_minutes: PositiveInt = 15
    refresh_token_ttl_days: PositiveInt = 30
    chat_api_key: SecretStr | None = None
    chat_base_url: str = "https://api.openai.com/v1"
    chat_model: str = "gpt-4.1-mini"
    chat_timeout_seconds: PositiveFloat = 30.0
    chat_max_connections: PositiveInt = 20
    chat_max_output_tokens: PositiveInt = 16_384
    chat_max_retries: Annotated[int, Field(ge=0, le=5)] = 5
    chat_retry_initial_delay_seconds: PositiveFloat = 5.0
    chat_retry_backoff_multiplier: PositiveFloat = 2.0
    chat_retry_max_delay_seconds: PositiveFloat = 80.0
    chat_circuit_failure_threshold: PositiveInt = 5
    chat_circuit_recovery_seconds: PositiveFloat = 60.0
    tool_circuit_failure_threshold: PositiveInt = 5
    tool_circuit_recovery_seconds: PositiveFloat = 60.0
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
