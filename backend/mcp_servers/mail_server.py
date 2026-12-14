"""FastMCP streamable-HTTP server exposing create_draft and send_draft tools."""

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from mcp_servers.config import mcp_settings
from mcp_servers.mail_provider import (
    CreateDraftInput,
    DraftResult,
    SendDraftInput,
    SendResult,
    get_mail_provider,
    resolve_attachment_paths,
)

mcp = FastMCP(
    name="mail-mcp-server",
    instructions=(
        "Creates email drafts with resume attachments from STORAGE_DIR. "
        "Sending drafts is disabled unless ALLOW_SEND=true."
    ),
    host=mcp_settings.MCP_HOST,
    port=mcp_settings.MAIL_MCP_PORT,
)


@mcp.tool(
    description=(
        "Create an email draft addressed to `to` with `subject`, `body`, and optional "
        "`attachment_paths` resolved inside STORAGE_DIR. Never sends automatically."
    )
)
async def create_draft(
    to: Annotated[str, Field(description="Recipient email address.")],
    subject: Annotated[str, Field(description="Email subject line.")],
    body: Annotated[str, Field(description="Plain-text email body.")],
    attachment_paths: Annotated[
        list[str] | None,
        Field(description="Optional list of attachment paths relative to STORAGE_DIR."),
    ] = None,
) -> DraftResult:
    """Validate draft inputs and attachment paths, then create a draft via active provider."""
    params = CreateDraftInput(
        to=to,
        subject=subject,
        body=body,
        attachment_paths=attachment_paths or [],
    )
    storage_dir = mcp_settings.resolve_backend_path(mcp_settings.STORAGE_DIR)
    attachment_files = resolve_attachment_paths(params.attachment_paths, storage_dir)
    provider = get_mail_provider()
    return await provider.create_draft(params, attachment_files)


@mcp.tool(
    description=(
        "Send a previously created draft by `draft_id`. "
        "Blocked and returns an error unless ALLOW_SEND=true in configuration."
    )
)
async def send_draft(
    draft_id: Annotated[str, Field(description="Identifier of the draft to send.")],
) -> SendResult:
    """Send an approved draft only when ALLOW_SEND is explicitly enabled."""
    if not mcp_settings.ALLOW_SEND:
        raise ValueError(
            "Sending emails is disabled (ALLOW_SEND=false). "
            "Approve the draft and set ALLOW_SEND=true to send."
        )
    validated = SendDraftInput(draft_id=draft_id)
    provider = get_mail_provider()
    return await provider.send_draft(validated.draft_id)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
