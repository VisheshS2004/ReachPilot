"""LLM factory initializing the configured chat model with timeout and token cap."""

from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import settings


def get_llm(temperature: float = 0.0, max_tokens: int | None = None) -> BaseChatModel:
    """Initialize the configured chat model via init_chat_model."""
    settings.sync_env_keys()
    effective_max_tokens = max_tokens or settings.LLM_MAX_OUTPUT_TOKENS
    effective_timeout = settings.LLM_TIMEOUT_SECONDS
    extra_kwargs: dict[str, Any] = {}

    if settings.LLM_MODEL.startswith("google_genai:"):
        # Gemini thinking tokens share max_output_tokens; keep >= 2048 and 60s timeout.
        if effective_max_tokens < 2048:
            effective_max_tokens = 2048
        if effective_timeout < 60.0:
            effective_timeout = 60.0
        lower_name = settings.LLM_MODEL.lower()
        if "flash" in lower_name and "3.5-flash-lite" not in lower_name:
            extra_kwargs["thinking_budget"] = 0

    return init_chat_model(
        settings.LLM_MODEL,
        temperature=temperature,
        max_tokens=effective_max_tokens,
        timeout=effective_timeout,
        max_retries=0,
        **extra_kwargs,
    )
