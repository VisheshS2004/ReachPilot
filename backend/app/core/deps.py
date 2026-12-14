"""FastAPI request dependencies (currently provides stubbed dev user identity)."""

from uuid import UUID

from app.core.config import settings


async def get_current_user_id() -> UUID:
    """Return the current user ID (stubbed via DEV_USER_ID until auth is added)."""
    return settings.DEV_USER_ID
