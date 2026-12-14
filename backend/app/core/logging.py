"""Structured logging with run_id/lead_id context, email redaction, and optional LangSmith setup."""

import contextlib
import contextvars
import json
import logging
import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime

from app.core.config import settings

run_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)
lead_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("lead_id", default=None)

_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"
)


def redact_emails(text: str) -> str:
    """Mask email local-parts in log text so raw addresses are never emitted."""
    return _EMAIL_RE.sub(r"\1***@\3", text)


@contextlib.contextmanager
def log_context(
    run_id: str | None = None,
    lead_id: str | None = None,
) -> Iterator[None]:
    """Bind run_id and/or lead_id to contextvars for structured log attribution."""
    tokens: list[tuple[contextvars.ContextVar[str | None], contextvars.Token[str | None]]] = []
    if run_id is not None:
        tokens.append((run_id_ctx, run_id_ctx.set(run_id)))
    if lead_id is not None:
        tokens.append((lead_id_ctx, lead_id_ctx.set(lead_id)))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


class RedactingContextFilter(logging.Filter):
    """Attach active run_id/lead_id to every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "run_id") or record.run_id is None:
            record.run_id = run_id_ctx.get()
        if not hasattr(record, "lead_id") or record.lead_id is None:
            record.lead_id = lead_id_ctx.get()
        return True


class StructuredFormatter(logging.Formatter):
    """Format log records as JSON (or compact text) with email redaction applied."""

    def __init__(self, fmt_mode: str = "json") -> None:
        super().__init__()
        self.fmt_mode = fmt_mode

    def format(self, record: logging.LogRecord) -> str:
        raw_message = record.getMessage()
        safe_message = redact_emails(raw_message)
        run_id = getattr(record, "run_id", None)
        lead_id = getattr(record, "lead_id", None)

        if self.fmt_mode == "text":
            ctx = " ".join(
                part
                for part in (
                    f"run_id={run_id}" if run_id else "",
                    f"lead_id={lead_id}" if lead_id else "",
                )
                if part
            )
            prefix = f"[{record.levelname}] {record.name}"
            if ctx:
                prefix = f"{prefix} ({ctx})"
            line = f"{prefix}: {safe_message}"
            if record.exc_info:
                line = f"{line}\n{redact_emails(self.formatException(record.exc_info))}"
            return line

        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": safe_message,
        }
        if run_id is not None:
            payload["run_id"] = run_id
        if lead_id is not None:
            payload["lead_id"] = lead_id
        if record.exc_info:
            payload["exception"] = redact_emails(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging() -> None:
    """Configure root logger formatting, redaction filter, and log level."""
    root = logging.getLogger()
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    root.setLevel(level)

    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.addFilter(RedactingContextFilter())
    handler.setFormatter(StructuredFormatter(settings.LOG_FORMAT))

    root.handlers.clear()
    root.addHandler(handler)


def configure_langsmith_tracing() -> None:
    """Enable optional LangSmith tracing env vars when configured in settings."""
    if settings.LANGCHAIN_TRACING_V2:
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
    if settings.LANGSMITH_API_KEY.strip():
        os.environ.setdefault("LANGSMITH_API_KEY", settings.LANGSMITH_API_KEY.strip())
        os.environ.setdefault("LANGCHAIN_API_KEY", settings.LANGSMITH_API_KEY.strip())
    if settings.LANGSMITH_PROJECT.strip():
        os.environ.setdefault("LANGSMITH_PROJECT", settings.LANGSMITH_PROJECT.strip())
        os.environ.setdefault("LANGCHAIN_PROJECT", settings.LANGSMITH_PROJECT.strip())
