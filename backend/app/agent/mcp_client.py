"""Cached MultiServerMCPClient connecting to profile, email, and mail MCP servers."""

import asyncio

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from app.core.config import settings

_tools_lock = asyncio.Lock()
_cached_tools: list[BaseTool] | None = None


def build_mcp_client() -> MultiServerMCPClient:
    """Create a MultiServerMCPClient configured from env URLs over streamable_http."""
    return MultiServerMCPClient(
        {
            "profile": {
                "transport": "streamable_http",
                "url": settings.PROFILE_MCP_URL,
            },
            "email": {
                "transport": "streamable_http",
                "url": settings.EMAIL_MCP_URL,
            },
            "mail": {
                "transport": "streamable_http",
                "url": settings.MAIL_MCP_URL,
            },
        }
    )


def set_tools_cache(tools: list[BaseTool] | None) -> None:
    """Override or clear the cached MCP tool list (useful for tests)."""
    global _cached_tools
    _cached_tools = tools


async def get_tools(force_refresh: bool = False) -> list[BaseTool]:
    """Return cached LangChain tools loaded from the configured MCP servers."""
    global _cached_tools
    if _cached_tools is not None and not force_refresh:
        return _cached_tools

    async with _tools_lock:
        if _cached_tools is not None and not force_refresh:
            return _cached_tools
        client = build_mcp_client()
        tools = await client.get_tools()
        for tool in tools:
            # Propagate MCP tool execution errors directly instead of swallowing into strings.
            if hasattr(tool, "handle_tool_error"):
                tool.handle_tool_error = False
        _cached_tools = tools
        return _cached_tools


async def get_tool_by_name(name: str) -> BaseTool:
    """Fetch a single MCP tool by name from the cached tool registry."""
    tools = await get_tools()
    for tool in tools:
        if tool.name == name:
            return tool
    raise KeyError(f"MCP tool '{name}' not found among {[t.name for t in tools]}")
