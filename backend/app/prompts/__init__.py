"""Prompt template and spam-phrase loader for all Part 4 LLM steps."""

from functools import lru_cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=16)
def load_prompt(name: str) -> tuple[str, str]:
    """Load a versioned Markdown prompt from app/prompts/<name>.md.

    Returns (version, body_text).
    """
    path = PROMPTS_DIR / f"{name}.md"
    raw = path.read_text(encoding="utf-8").strip()
    lines = raw.splitlines()
    version = "1.0"
    body_start = 0
    if lines and lines[0].startswith("<!--") and "version:" in lines[0]:
        version = lines[0].split("version:", 1)[1].replace("-->", "").strip()
        body_start = 1
    body = "\n".join(lines[body_start:]).strip()
    return version, body


def render_prompt(prompt_name: str, /, **kwargs: object) -> str:
    """Load and format a named prompt template with keyword arguments."""
    _, body = load_prompt(prompt_name)
    return body.format(**kwargs)


@lru_cache(maxsize=1)
def load_spam_phrases() -> tuple[str, ...]:
    """Load lowercased spam phrases from app/prompts/spam_phrases.txt."""
    path = PROMPTS_DIR / "spam_phrases.txt"
    phrases: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cleaned = line.strip().lower()
        if cleaned and not cleaned.startswith("#"):
            phrases.append(cleaned)
    return tuple(phrases)
