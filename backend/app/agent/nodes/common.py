"""Shared retry (with exponential backoff + jitter), timeout, and payload parsing helpers."""

import asyncio
import json
import random
from collections.abc import Awaitable, Callable
from typing import Any


async def call_with_retries[T](
    fn: Callable[[], Awaitable[T]],
    max_retries: int = 2,
    backoff_seconds: float = 1.0,
    timeout_seconds: float | None = None,
    jitter_ratio: float = 0.25,
) -> T:
    """Execute an async operation with optional per-attempt timeout and jittered backoff."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            coro = fn()
            if timeout_seconds is not None:
                return await asyncio.wait_for(coro, timeout=timeout_seconds)
            return await coro
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries:
                base = backoff_seconds * (2**attempt)
                jitter = random.uniform(0.0, base * jitter_ratio) if jitter_ratio > 0 else 0.0
                await asyncio.sleep(base + jitter)
                continue
    assert last_exc is not None
    raise last_exc


def format_exception_detail(exc: Exception) -> str:
    """Format an exception with its class name even if str(exc) is empty."""
    detail = str(exc).strip()
    if detail:
        return f"{type(exc).__name__}: {detail}"
    return type(exc).__name__


def parse_tool_payload(raw: Any) -> dict[str, Any]:
    """Normalize an MCP tool invocation output into a Python dictionary."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ValueError("MCP tool returned an empty response.")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(text) from exc
        if isinstance(parsed, dict):
            return parsed
    if isinstance(raw, list):
        text_parts: list[str] = []
        for item in raw:
            candidate: str | None = None
            if isinstance(item, dict) and "text" in item and isinstance(item["text"], str):
                candidate = item["text"].strip()
            elif isinstance(item, str):
                candidate = item.strip()
            if not candidate:
                continue
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                text_parts.append(candidate)
        if text_parts:
            raise RuntimeError(" ".join(text_parts))
    raise ValueError(f"Unexpected MCP tool response format: {type(raw).__name__}")
