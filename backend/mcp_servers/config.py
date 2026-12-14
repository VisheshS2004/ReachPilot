"""Pydantic settings configuration for the profile, email finder, and mail MCP servers."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

SUPPORTED_EMAIL_PROVIDERS = {"mock", "prospeo", "hunter", "manual", "http"}


class MCPSettings(BaseSettings):
    """Environment-backed settings shared across all local MCP servers."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    MCP_HOST: str = "127.0.0.1"
    PROFILE_MCP_PORT: int = 8101
    EMAIL_MCP_PORT: int = 8102
    MAIL_MCP_PORT: int = 8103
    HTTP_TIMEOUT_SECONDS: float = Field(default=12.0, ge=10.0, le=15.0)

    # Profile MCP Server
    PROFILE_PROVIDER: Literal["manual", "mock", "http"] = "manual"
    PROFILE_API_BASE_URL: str = ""
    PROFILE_API_KEY: str = ""

    # Email Finder MCP Server (chain + cache + monthly credits)
    EMAIL_PROVIDERS: str = "hunter,manual"
    PROSPEO_API_KEY: str = ""
    HUNTER_API_KEY: str = ""
    PROSPEO_MONTHLY_LIMIT: int = 100
    HUNTER_MONTHLY_LIMIT: int = 50
    PROSPEO_CREDITS_PER_HIT: int = 1
    HUNTER_CREDITS_PER_HIT: int = 1
    MOCK_CREDITS_PER_HIT: int = 1
    HTTP_CREDITS_PER_HIT: int = 1
    EMAIL_CACHE_TTL_DAYS: int = 30
    NOT_FOUND_TTL_DAYS: int = 7
    EMAIL_API_BASE_URL: str = ""
    EMAIL_API_KEY: str = ""

    # Mail MCP Server
    MAIL_PROVIDER: Literal["mock", "gmail"] = "mock"
    ALLOW_SEND: bool = False
    STORAGE_DIR: Path = Path("./storage")
    OUTBOX_DIR: Path = Path("./outbox")
    GMAIL_CREDENTIALS_PATH: Path = Path("./secrets/gmail_credentials.json")
    GMAIL_TOKEN_PATH: Path = Path("./secrets/gmail_token.json")

    def resolve_backend_path(self, path: Path) -> Path:
        """Resolve a configured path relative to backend/ unless already absolute."""
        return (BACKEND_DIR / path).resolve()

    @property
    def email_provider_chain(self) -> list[str]:
        """Parse EMAIL_PROVIDERS into an ordered list of validated provider names."""
        providers: list[str] = []
        for raw in self.EMAIL_PROVIDERS.split(","):
            name = raw.strip().lower()
            if not name:
                continue
            if name not in SUPPORTED_EMAIL_PROVIDERS:
                raise ValueError(f"Unsupported email provider in EMAIL_PROVIDERS: '{name}'")
            providers.append(name)
        return providers

    def monthly_limit_for(self, provider: str) -> int | None:
        """Return the configured monthly credit limit for a provider, if capped."""
        limits: dict[str, int] = {
            "prospeo": self.PROSPEO_MONTHLY_LIMIT,
            "hunter": self.HUNTER_MONTHLY_LIMIT,
        }
        return limits.get(provider)

    def credits_per_hit_for(self, provider: str) -> int:
        """Return credits charged when a provider finds an email."""
        costs: dict[str, int] = {
            "prospeo": self.PROSPEO_CREDITS_PER_HIT,
            "hunter": self.HUNTER_CREDITS_PER_HIT,
            "mock": self.MOCK_CREDITS_PER_HIT,
            "http": self.HTTP_CREDITS_PER_HIT,
            "manual": 0,
        }
        return costs.get(provider, 1)


mcp_settings = MCPSettings()
