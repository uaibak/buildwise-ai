from __future__ import annotations

import base64
from pathlib import Path
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[3] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["development", "testing", "production"] = Field(
        default="development", alias="BUILDWISE_ENV"
    )
    debug: bool = Field(default=False, alias="BUILDWISE_DEBUG")

    database_url: str = Field(
        default="postgresql+asyncpg://buildwise:buildwise@localhost:5432/buildwise",
        alias="DATABASE_URL",
    )
    database_sync_url: str = Field(
        default="postgresql+psycopg://buildwise:buildwise@localhost:5432/buildwise",
        alias="DATABASE_SYNC_URL",
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    encryption_key: str = Field(default="", alias="BUILDWISE_ENCRYPTION_KEY")
    encryption_key_id: str = Field(default="local-dev-1", alias="BUILDWISE_ENCRYPTION_KEY_ID")
    kms_provider: Literal["local", "external"] = Field(
        default="local", alias="BUILDWISE_KMS_PROVIDER"
    )
    external_kms_key_id: str = Field(default="", alias="BUILDWISE_EXTERNAL_KMS_KEY_ID")

    jwt_secret: str = Field(default="", alias="BUILDWISE_JWT_SECRET")
    jwt_algorithm: str = Field(default="HS256", alias="BUILDWISE_JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=60, alias="BUILDWISE_JWT_EXPIRE_MINUTES", ge=1)

    allow_insecure_http: bool = Field(default=False, alias="BUILDWISE_ALLOW_INSECURE_HTTP")
    allow_local_ai_endpoints: bool = Field(
        default=False, alias="BUILDWISE_ALLOW_LOCAL_AI_ENDPOINTS"
    )
    approved_local_endpoints: str = Field(
        default="localhost:11434,127.0.0.1:11434,localhost:1234,127.0.0.1:1234",
        alias="BUILDWISE_APPROVED_LOCAL_ENDPOINTS",
    )

    ai_http_timeout_seconds: float = Field(default=60.0, alias="AI_HTTP_TIMEOUT_SECONDS", gt=0)
    ai_max_retries: int = Field(default=2, alias="AI_MAX_RETRIES", ge=0, le=5)
    ai_max_prompt_chars: int = Field(default=60_000, alias="AI_MAX_PROMPT_CHARS", ge=1000)
    ai_max_redirects: int = Field(default=0, alias="AI_MAX_REDIRECTS", ge=0, le=3)

    redis_prefix: str = Field(default="bw:", alias="BUILDWISE_REDIS_PREFIX")
    ai_rate_limit_enabled: bool = Field(default=True, alias="AI_RATE_LIMIT_ENABLED")
    ai_rate_limit_requests_per_minute: int = Field(
        default=30, alias="AI_RATE_LIMIT_REQUESTS_PER_MINUTE", ge=1, le=10_000
    )
    ai_rate_limit_burst: int = Field(default=10, alias="AI_RATE_LIMIT_BURST", ge=1, le=1000)
    ai_confirmation_ttl_seconds: int = Field(
        default=300, alias="AI_CONFIRMATION_TTL_SECONDS", ge=30, le=3600
    )
    ai_health_failure_threshold: int = Field(
        default=3, alias="AI_HEALTH_FAILURE_THRESHOLD", ge=1, le=20
    )
    ai_health_cooldown_seconds: int = Field(
        default=300, alias="AI_HEALTH_COOLDOWN_SECONDS", ge=10, le=86_400
    )
    ai_quota_reservation_enabled: bool = Field(
        default=True, alias="AI_QUOTA_RESERVATION_ENABLED"
    )

    managed_openai_api_key: str = Field(default="", alias="BUILDWISE_MANAGED_OPENAI_API_KEY")
    managed_anthropic_api_key: str = Field(default="", alias="BUILDWISE_MANAGED_ANTHROPIC_API_KEY")
    managed_gemini_api_key: str = Field(default="", alias="BUILDWISE_MANAGED_GEMINI_API_KEY")

    cors_origins: str = Field(
        default=(
            "http://localhost:3000,http://127.0.0.1:3000,"
            "http://localhost:3001,http://127.0.0.1:3001,"
            "http://localhost:3002,http://127.0.0.1:3002,"
            "http://localhost,capacitor://localhost"
        ),
        alias="BUILDWISE_CORS_ORIGINS",
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    @field_validator("encryption_key")
    @classmethod
    def validate_encryption_key(cls, value: str) -> str:
        if not value:
            return value
        try:
            decoded = base64.urlsafe_b64decode(value.encode("ascii"))
        except Exception as exc:  # noqa: BLE001 - configuration error surfaces clearly
            raise ValueError("BUILDWISE_ENCRYPTION_KEY must be urlsafe base64") from exc
        if len(decoded) != 32:
            raise ValueError("BUILDWISE_ENCRYPTION_KEY must decode to exactly 32 bytes")
        return value

    @model_validator(mode="after")
    def validate_environment_requirements(self) -> Settings:
        if self.environment == "production":
            if not self.encryption_key and self.kms_provider != "external":
                raise ValueError("Production requires BUILDWISE_ENCRYPTION_KEY or external KMS")
            if not self.jwt_secret or self.jwt_secret == "replace-with-a-long-random-secret":
                raise ValueError("Production requires a strong BUILDWISE_JWT_SECRET")
            if self.allow_insecure_http:
                raise ValueError("Insecure HTTP is forbidden in production")
            if self.debug:
                raise ValueError("Debug mode is forbidden in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_testing(self) -> bool:
        return self.environment == "testing"

    @property
    def approved_local_endpoint_set(self) -> frozenset[str]:
        parts = (p.strip().lower() for p in self.approved_local_endpoints.split(","))
        return frozenset(p for p in parts if p)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
