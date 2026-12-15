"""Pluggable file storage interface and local filesystem implementation."""

import asyncio
from abc import ABC, abstractmethod
from pathlib import Path

from app.core.config import settings


class StorageBackend(ABC):
    """Abstract storage interface so local disk can be swapped for S3 later."""

    @abstractmethod
    async def save(self, key: str, data: bytes) -> str:
        """Persist bytes under the given key and return the stored key."""

    @abstractmethod
    async def read(self, key: str) -> bytes:
        """Read bytes stored at the given key."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Delete the object stored at the given key if it exists."""

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """Return True if the object stored at the given key exists."""


class LocalStorage(StorageBackend):
    """Local filesystem storage implementation."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()

    def _resolve_path(self, key: str) -> Path:
        target = (self.base_dir / key).resolve()
        if not target.is_relative_to(self.base_dir):
            raise ValueError(f"Invalid storage key outside base directory: {key}")
        return target

    async def save(self, key: str, data: bytes) -> str:
        target = self._resolve_path(key)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await asyncio.to_thread(_write)
        return Path(key).as_posix()

    async def read(self, key: str) -> bytes:
        target = self._resolve_path(key)
        return await asyncio.to_thread(target.read_bytes)

    async def delete(self, key: str) -> None:
        target = self._resolve_path(key)

        def _unlink() -> None:
            if target.exists():
                target.unlink()

        await asyncio.to_thread(_unlink)

    async def exists(self, key: str) -> bool:
        target = self._resolve_path(key)
        return await asyncio.to_thread(target.is_file)


def get_storage() -> StorageBackend:
    """FastAPI dependency returning the configured storage backend."""
    return LocalStorage(settings.resolved_storage_dir)
