"""Verification script connecting to all three local MCP servers to list and invoke tools."""

import asyncio
import json
import sys
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from mcp_servers.config import mcp_settings  # noqa: E402


async def inspect_server(name: str, url: str, calls: list[tuple[str, dict[str, object]]]) -> None:
    """Connect to a streamable-HTTP MCP server, list its tools, and invoke sample calls."""
    print(f"\n=== {name} ({url}) ===")
    async with streamable_http_client(url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            tool_names = [tool.name for tool in tools_result.tools]
            print("Tools:", tool_names)

            for tool_name, arguments in calls:
                result = await session.call_tool(tool_name, arguments)
                payload = [getattr(item, "text", str(item)) for item in result.content]
                print(f"Call {tool_name}({arguments}) -> isError={result.isError}")
                for text in payload:
                    try:
                        print(json.dumps(json.loads(text), indent=2))
                    except json.JSONDecodeError:
                        print(text)


async def main() -> None:
    """Verify profile, email, and mail MCP servers over streamable HTTP."""
    host = mcp_settings.MCP_HOST
    profile_url = f"http://{host}:{mcp_settings.PROFILE_MCP_PORT}/mcp"
    email_url = f"http://{host}:{mcp_settings.EMAIL_MCP_PORT}/mcp"
    mail_url = f"http://{host}:{mcp_settings.MAIL_MCP_PORT}/mcp"

    await inspect_server(
        "profile_server",
        profile_url,
        [("get_profile", {"linkedin_url": "https://www.linkedin.com/in/jane-doe/"})],
    )
    await inspect_server(
        "email_server",
        email_url,
        [
            (
                "find_email",
                {
                    "linkedin_url": "https://www.linkedin.com/in/jane-doe/",
                    "first_name": "Jane",
                    "last_name": "Doe",
                    "company_domain": "acmecloud.io",
                },
            ),
            ("get_credit_usage", {}),
        ],
    )
    await inspect_server(
        "mail_server",
        mail_url,
        [
            (
                "create_draft",
                {
                    "to": "jane.doe@acmecloud.io",
                    "subject": "Backend Engineer Role",
                    "body": "Hi Jane, reaching out regarding the backend engineering role.",
                    "attachment_paths": [],
                },
            )
        ],
    )


if __name__ == "__main__":
    asyncio.run(main())
