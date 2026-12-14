"""Mail provider interface, MockMailProvider (.eml outbox), and Gmail API OAuth provider."""

import asyncio
import base64
import mimetypes
from abc import ABC, abstractmethod
from email.message import EmailMessage
from pathlib import Path
from typing import Literal
from uuid import uuid4

import google_auth_httplib2
import httplib2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from pydantic import BaseModel, Field, field_validator

from mcp_servers.config import mcp_settings

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]


class CreateDraftInput(BaseModel):
    """Validated input parameters for create_draft."""

    to: str
    subject: str
    body: str
    attachment_paths: list[str] = Field(default_factory=list)

    @field_validator("to", "subject", "body")
    @classmethod
    def require_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be empty.")
        return stripped


class SendDraftInput(BaseModel):
    """Validated input parameters for send_draft."""

    draft_id: str

    @field_validator("draft_id")
    @classmethod
    def validate_draft_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or "/" in stripped or "\\" in stripped or ".." in stripped:
            raise ValueError("Invalid draft_id.")
        return stripped


class DraftResult(BaseModel):
    """Structured output returned when creating an email draft."""

    draft_id: str
    status: Literal["draft"]
    to: str
    subject: str
    attachments: list[str] = Field(default_factory=list)
    provider: str
    file_path: str | None = None


class SendResult(BaseModel):
    """Structured output returned when sending an existing draft."""

    draft_id: str
    status: Literal["sent"]
    provider: str


def resolve_attachment_paths(raw_paths: list[str], storage_dir: Path) -> list[Path]:
    """Resolve attachment paths strictly within STORAGE_DIR, rejecting path traversal."""
    base = storage_dir.resolve()
    resolved: list[Path] = []
    for raw in raw_paths:
        cleaned = raw.strip()
        if not cleaned:
            raise ValueError("Attachment path must not be empty.")
        candidate = Path(cleaned)
        target = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()
        if not target.is_relative_to(base):
            raise ValueError(
                f"Attachment path '{raw}' resolves outside STORAGE_DIR (path traversal rejected)."
            )
        if not target.is_file():
            raise ValueError(f"Attachment file not found inside STORAGE_DIR: '{raw}'.")
        resolved.append(target)
    return resolved


def build_email_message(
    to: str,
    subject: str,
    body: str,
    attachment_files: list[Path],
) -> EmailMessage:
    """Construct a MIME EmailMessage with optional file attachments."""
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    for file_path in attachment_files:
        mime_type, _ = mimetypes.guess_type(file_path.name)
        maintype, subtype = (mime_type or "application/octet-stream").split("/", 1)
        data = file_path.read_bytes()
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=file_path.name)
    return msg


class MailProvider(ABC):
    """Abstract interface for creating email drafts and sending approved drafts."""

    @abstractmethod
    async def create_draft(
        self,
        params: CreateDraftInput,
        attachment_files: list[Path],
    ) -> DraftResult:
        """Create a draft email without sending it."""

    @abstractmethod
    async def send_draft(self, draft_id: str) -> SendResult:
        """Send a previously created draft."""


class MockMailProvider(MailProvider):
    """Development mail provider writing RFC 2822 .eml files to backend/outbox/."""

    def __init__(self, outbox_dir: Path) -> None:
        self.outbox_dir = outbox_dir.resolve()

    async def create_draft(
        self,
        params: CreateDraftInput,
        attachment_files: list[Path],
    ) -> DraftResult:
        draft_id = f"draft_{uuid4().hex[:12]}"
        target = self.outbox_dir / f"{draft_id}.eml"

        def _write() -> None:
            self.outbox_dir.mkdir(parents=True, exist_ok=True)
            msg = build_email_message(params.to, params.subject, params.body, attachment_files)
            msg["X-Draft-ID"] = draft_id
            target.write_bytes(msg.as_bytes())

        await asyncio.to_thread(_write)
        return DraftResult(
            draft_id=draft_id,
            status="draft",
            to=params.to,
            subject=params.subject,
            attachments=[p.name for p in attachment_files],
            provider="mock",
            file_path=str(target),
        )

    async def send_draft(self, draft_id: str) -> SendResult:
        if not mcp_settings.ALLOW_SEND:
            raise ValueError("Sending is disabled (ALLOW_SEND=false).")

        draft_file = (self.outbox_dir / f"{draft_id}.eml").resolve()
        if not draft_file.is_relative_to(self.outbox_dir) or not draft_file.is_file():
            raise ValueError(f"Draft '{draft_id}' not found in outbox.")

        sent_file = self.outbox_dir / f"{draft_id}.sent.eml"

        def _mark_sent() -> None:
            draft_file.replace(sent_file)

        await asyncio.to_thread(_mark_sent)
        return SendResult(draft_id=draft_id, status="sent", provider="mock")


class GmailMailProvider(MailProvider):
    """Gmail API mail provider using OAuth 2.0 desktop credentials (gmail.compose)."""

    def __init__(self, token_path: Path, timeout_seconds: float = 12.0) -> None:
        self.token_path = token_path.resolve()
        self.timeout_seconds = timeout_seconds

    def _load_credentials(self) -> Credentials:
        if not self.token_path.is_file():
            raise ValueError(
                f"Gmail OAuth token not found at '{self.token_path}'. "
                "Run scripts/gmail_auth.py first."
            )
        creds = Credentials.from_authorized_user_file(str(self.token_path), GMAIL_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self.token_path.write_text(creds.to_json(), encoding="utf-8")
        if not creds.valid:
            raise ValueError("Gmail OAuth credentials are invalid; re-run scripts/gmail_auth.py.")
        return creds

    def _build_service(self):
        creds = self._load_credentials()
        http = google_auth_httplib2.AuthorizedHttp(
            creds,
            http=httplib2.Http(timeout=self.timeout_seconds),
        )
        return build("gmail", "v1", http=http, cache_discovery=False)

    async def create_draft(
        self,
        params: CreateDraftInput,
        attachment_files: list[Path],
    ) -> DraftResult:
        def _create() -> str:
            service = self._build_service()
            msg = build_email_message(params.to, params.subject, params.body, attachment_files)
            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            created = (
                service.users()
                .drafts()
                .create(userId="me", body={"message": {"raw": raw}})
                .execute()
            )
            return str(created["id"])

        draft_id = await asyncio.to_thread(_create)
        return DraftResult(
            draft_id=draft_id,
            status="draft",
            to=params.to,
            subject=params.subject,
            attachments=[p.name for p in attachment_files],
            provider="gmail",
            file_path=None,
        )

    async def send_draft(self, draft_id: str) -> SendResult:
        if not mcp_settings.ALLOW_SEND:
            raise ValueError("Sending is disabled (ALLOW_SEND=false).")

        def _send() -> None:
            service = self._build_service()
            service.users().drafts().send(userId="me", body={"id": draft_id}).execute()

        await asyncio.to_thread(_send)
        return SendResult(draft_id=draft_id, status="sent", provider="gmail")


def get_mail_provider() -> MailProvider:
    """Instantiate the configured MailProvider from environment settings."""
    if mcp_settings.MAIL_PROVIDER == "gmail":
        token_path = mcp_settings.resolve_backend_path(mcp_settings.GMAIL_TOKEN_PATH)
        return GmailMailProvider(
            token_path=token_path,
            timeout_seconds=mcp_settings.HTTP_TIMEOUT_SECONDS,
        )
    outbox_dir = mcp_settings.resolve_backend_path(mcp_settings.OUTBOX_DIR)
    return MockMailProvider(outbox_dir=outbox_dir)
