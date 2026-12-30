"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

# Load .env once at application startup without overriding values explicitly
# provided by the process launcher, shell, or test suite (including STAFF_ID="").
load_dotenv(ENV_FILE, override=False)


class Settings(BaseSettings):
    """Runtime settings for both the stdio MCP server and FastAPI HTTP app."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL connection settings (loaded from environment / .env — no hardcoded password)
    database_url: str = Field(alias="DATABASE_URL")
    test_database_url: str | None = Field(default=None, alias="TEST_DATABASE_URL")
    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")

    # Authentication mode: "fixture" (local default) or "jwt" (OAuth 2.1 / OIDC Bearer JWT)
    auth_mode: Literal["fixture", "jwt"] = Field(default="fixture", alias="AUTH_MODE")
    staff_id: str | None = Field(default=None, alias="STAFF_ID")

    # JWT verification settings (required when AUTH_MODE=jwt)
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_secret: str | None = Field(default=None, alias="JWT_SECRET")
    jwt_public_key: str | None = Field(default=None, alias="JWT_PUBLIC_KEY")
    jwt_issuer: str | None = Field(default=None, alias="JWT_ISSUER")
    jwt_audience: str | None = Field(default=None, alias="JWT_AUDIENCE")

    # FastAPI server settings
    api_host: str = Field(default="127.0.0.1", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings (tests can call get_settings.cache_clear())."""
    return Settings()  # type: ignore[call-arg]


def configure_logging(level: str | None = None) -> logging.Logger:
    """Configure structured logging strictly to stderr so stdio MCP stdout stays clean."""
    resolved_level = (level or get_settings().log_level).upper()
    root_logger = logging.getLogger("community_bridge")
    if not root_logger.handlers:
        stderr_handler = logging.StreamHandler(sys.stderr)
        log_formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        stderr_handler.setFormatter(log_formatter)
        root_logger.addHandler(stderr_handler)
    root_logger.setLevel(getattr(logging, resolved_level, logging.INFO))
    root_logger.propagate = False
    return root_logger
