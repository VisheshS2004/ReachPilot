"""LangGraph checkpointer lifecycle (MemorySaver or AsyncPostgresSaver with psycopg pool)."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import settings

ALLOWED_MSGPACK_MODULES = [
    ("app.agent.state", "EmailDraft"),
    ("app.agent.state", "HookItem"),
    ("app.agent.state", "Lead"),
    ("app.agent.state", "LeadInput"),
    ("app.agent.state", "LeadProfile"),
    ("app.agent.state", "LeadStatus"),
    ("app.agent.state", "ResumeInfo"),
]

_checkpointer: BaseCheckpointSaver | None = None
_pool: AsyncConnectionPool | None = None


def build_serde() -> JsonPlusSerializer:
    """Create a JsonPlusSerializer allowing our Pydantic state models."""
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_MSGPACK_MODULES)


async def init_checkpointer() -> BaseCheckpointSaver:
    """Initialize and return the configured LangGraph checkpointer."""
    global _checkpointer, _pool
    if _checkpointer is not None:
        return _checkpointer

    serde = build_serde()
    if settings.CHECKPOINTER == "postgres":
        conninfo = settings.effective_checkpoint_database_url
        _pool = AsyncConnectionPool(
            conninfo=conninfo,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
        )
        await _pool.open()
        saver = AsyncPostgresSaver(_pool, serde=serde)
        await saver.setup()
        _checkpointer = saver
        return _checkpointer

    _checkpointer = MemorySaver(serde=serde)
    return _checkpointer


async def close_checkpointer() -> None:
    """Close any active Postgres checkpointer connection pool on shutdown."""
    global _checkpointer, _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
    _checkpointer = None


def get_checkpointer() -> BaseCheckpointSaver:
    """Return the active checkpointer, falling back to an in-memory saver if uninitialized."""
    global _checkpointer
    if _checkpointer is None:
        _checkpointer = MemorySaver(serde=build_serde())
    return _checkpointer


def set_checkpointer(saver: BaseCheckpointSaver | None) -> None:
    """Override or reset the active checkpointer (useful in tests)."""
    global _checkpointer
    _checkpointer = saver
