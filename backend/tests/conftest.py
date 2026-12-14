"""Pytest fixtures providing an isolated async test database, storage directory, and AsyncClient."""

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent import checkpointer as checkpointer_mod
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.services import resume_analysis, run_runner
from app.services.storage import LocalStorage, get_storage


@pytest.fixture
async def db_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[AsyncSession, None]:
    """Provide a clean async test database session per test."""
    test_db_url = os.environ.get(
        "TEST_DATABASE_URL",
        f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
    )
    engine = create_async_engine(test_db_url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    monkeypatch.setattr(resume_analysis, "get_analysis_session_factory", lambda: session_factory)
    monkeypatch.setattr(run_runner, "get_run_session_factory", lambda: session_factory)
    checkpointer_mod.set_checkpointer(MemorySaver(serde=checkpointer_mod.build_serde()))
    async with session_factory() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def storage_dir(tmp_path: Path) -> Path:
    """Provide an isolated temporary storage directory per test."""
    path = tmp_path / "storage"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
async def client(
    db_session: AsyncSession,
    storage_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[AsyncClient, None]:
    """Provide an httpx AsyncClient wired to the test DB and temporary storage."""
    monkeypatch.setattr(settings, "STORAGE_DIR", storage_dir)

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    def _override_get_storage() -> LocalStorage:
        return LocalStorage(storage_dir)

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_storage] = _override_get_storage

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client

    app.dependency_overrides.clear()
