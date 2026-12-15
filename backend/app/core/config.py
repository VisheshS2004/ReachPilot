"""Pydantic settings loader for environment configuration and async DB URL normalization."""

import os
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = "postgresql+asyncpg://outreach:outreach@localhost:5432/outreach"
    MAX_RESUMES: int = 5
    MAX_UPLOAD_MB: int = 5
    STORAGE_DIR: Path = Path("./storage")
    DEV_USER_ID: UUID = UUID("00000000-0000-0000-0000-000000000001")

    # Agent, MCP & LLM settings
    PROFILE_MCP_URL: str = "http://127.0.0.1:8101/mcp"
    EMAIL_MCP_URL: str = "http://127.0.0.1:8102/mcp"
    MAIL_MCP_URL: str = "http://127.0.0.1:8103/mcp"
    PROFILE_PROVIDER: str = "manual"
    ALLOW_RISKY_EMAILS: bool = True
    ALLOW_SEND: bool = False
    MAX_URLS_PER_RUN: int = 20
    LLM_MODEL: str = "openai:gpt-4o-mini"
    OPENAI_API_KEY: str = ""
    GOOGLE_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    LLM_DRAFT_TEMPERATURE: float = 0.4
    LLM_MAX_OUTPUT_TOKENS: int = 2048
    USER_DISPLAY_NAME: str = "Outreach Sender"
    SELECT_MIN_CONFIDENCE: float = 0.5
    PERSONALIZE_MIN_CHARS: int = 200
    MAX_REVISIONS: int = 2

    # Part 5: Checkpointer & API CORS
    CHECKPOINTER: Literal["memory", "postgres"] = "memory"
    CHECKPOINT_DATABASE_URL: str = ""
    CORS_ORIGINS: str = "http://localhost:3000"
    API_SECRET_KEY: str = ""

    # Part 8: Reliability, Safety, Privacy, Observability & Security
    LLM_TIMEOUT_SECONDS: float = 60.0
    MCP_CALL_TIMEOUT_SECONDS: float = 20.0
    RUN_TIMEOUT_SECONDS: float = 300.0
    CONTACT_COOLDOWN_DAYS: int = 30
    MAX_EMAILS_PER_DAY: int = 10
    PROFILE_RETENTION_DAYS: int = 30
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REQUESTS: int = 120
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: Literal["json", "text"] = "json"
    LANGCHAIN_TRACING_V2: bool = False
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "outreach-agent"

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def ensure_async_postgres_driver(cls, value: str) -> str:
        """Rewrite standard postgres/postgresql URLs to use the asyncpg driver."""
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return value.replace("postgres://", "postgresql+asyncpg://", 1)
            if value.startswith("postgresql://"):
                return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value

    @property
    def max_upload_bytes(self) -> int:
        """Maximum allowed upload size in bytes."""
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def resolved_storage_dir(self) -> Path:
        """Resolve STORAGE_DIR relative to backend/ unless already absolute."""
        if self.STORAGE_DIR.is_absolute():
            return self.STORAGE_DIR.resolve()
        return (BACKEND_DIR / self.STORAGE_DIR).resolve()

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def effective_checkpoint_database_url(self) -> str:
        """Return plain postgresql:// URL for psycopg AsyncPostgresSaver."""
        if self.CHECKPOINT_DATABASE_URL.strip():
            return self.CHECKPOINT_DATABASE_URL.strip()
        return self.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://", 1)


    def sync_env_keys(self) -> None:
        """Export configured LLM provider keys from .env into os.environ for LangChain."""
        for attr in ("OPENAI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
            val = getattr(self, attr, "").strip()
            if val:
                os.environ.setdefault(attr, val)


settings = Settings()
