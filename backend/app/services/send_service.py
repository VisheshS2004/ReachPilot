"""Shared draft-creation and email-sending service with safety and pre-send checks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.mcp_client import get_tool_by_name
from app.agent.nodes.common import call_with_retries, format_exception_detail, parse_tool_payload
from app.agent.nodes.draft_email import _find_selected_resume
from app.agent.resumes import ensure_resume_file_on_disk
from app.agent.state import Lead, LeadStatus, ResumeInfo
from app.core.config import settings
from app.core.logging import log_context
from app.models.run import Run
from app.services.safety import (
    check_contact_cooldown,
    check_daily_limit,
    check_do_not_contact,
    record_contact_log,
)
from app.services.storage import get_storage

logger = logging.getLogger(__name__)

PreSendCheck = Callable[[Lead, Literal["draft", "send"]], str | None]
AsyncSafetyCheck = Callable[[AsyncSession, UUID, str], Awaitable[str | None]]

_send_safety_lock = asyncio.Lock()


def _check_has_email(lead: Lead, send_mode: Literal["draft", "send"]) -> str | None:
    if not lead.email:
        return "Lead has no email address."
    return None


def _check_has_draft(lead: Lead, send_mode: Literal["draft", "send"]) -> str | None:
    if lead.draft is None or not lead.draft.subject.strip() or not lead.draft.body.strip():
        return "Lead has no valid email draft."
    return None


def _check_has_resume(lead: Lead, send_mode: Literal["draft", "send"]) -> str | None:
    if not lead.selected_resume_id:
        return "Lead has no selected resume."
    return None


def _check_send_allowed(lead: Lead, send_mode: Literal["draft", "send"]) -> str | None:
    if send_mode == "send" and not settings.ALLOW_SEND:
        return "Sending is disabled (ALLOW_SEND=false)."
    return None


PRE_SEND_CHECKS: list[PreSendCheck] = [
    _check_has_email,
    _check_has_draft,
    _check_has_resume,
    _check_send_allowed,
]

async def _check_daily_limit_for_lead(
    db: AsyncSession,
    user_id: UUID,
    _email: str,
) -> str | None:
    return await check_daily_limit(db, user_id)


SAFETY_CHECKS: list[AsyncSafetyCheck] = [
    check_do_not_contact,
    check_contact_cooldown,
    _check_daily_limit_for_lead,
]


async def _resolve_run_user_id(
    db: AsyncSession,
    run_id: UUID | None,
    explicit_user_id: UUID | None,
) -> UUID:
    if explicit_user_id is not None:
        return explicit_user_id
    if run_id is not None:
        res = await db.execute(select(Run.user_id).where(Run.id == run_id))
        found = res.scalar_one_or_none()
        if found is not None:
            return found
    return settings.DEV_USER_ID


async def _run_send_with_session(
    db: AsyncSession,
    lead: Lead,
    send_mode: Literal["draft", "send"],
    resumes: list[ResumeInfo],
    user_id: UUID | None,
    run_id: UUID | None,
) -> Lead:
    updated = lead.model_copy(deep=True)
    effective_user_id = await _resolve_run_user_id(db, run_id, user_id)
    assert updated.email is not None and updated.draft is not None

    async with _send_safety_lock:
        for safety_fn in SAFETY_CHECKS:
            blocked_reason = await safety_fn(db, effective_user_id, updated.email)
            if blocked_reason:
                logger.info("Lead %s skipped by safety check: %s", updated.lead_id, blocked_reason)
                updated.status = LeadStatus.SKIPPED
                updated.skip_reason = blocked_reason
                updated.error = None
                return updated

        try:
            attachment_paths: list[str] = []
            if resumes:
                selected = _find_selected_resume(resumes, updated.selected_resume_id)
                if selected.file_path:
                    await ensure_resume_file_on_disk(db, get_storage(), selected)
                    attachment_paths = [selected.file_path]

            create_tool = await get_tool_by_name("create_draft")
            raw_draft = await call_with_retries(
                lambda: create_tool.ainvoke(
                    {
                        "to": updated.email,
                        "subject": updated.draft.subject,
                        "body": updated.draft.body,
                        "attachment_paths": attachment_paths,
                    }
                ),
                max_retries=2,
                timeout_seconds=settings.MCP_CALL_TIMEOUT_SECONDS,
            )
            draft_payload = parse_tool_payload(raw_draft)
            draft_id = str(draft_payload["draft_id"])
            updated.mail_draft_id = draft_id

            if send_mode == "send" and settings.ALLOW_SEND:
                send_tool = await get_tool_by_name("send_draft")
                await call_with_retries(
                    lambda: send_tool.ainvoke({"draft_id": draft_id}),
                    max_retries=2,
                    timeout_seconds=settings.MCP_CALL_TIMEOUT_SECONDS,
                )
                updated.status = LeadStatus.SENT
                updated.sent_at = datetime.now(UTC)
                action: Literal["draft_created", "sent"] = "sent"
            else:
                updated.status = LeadStatus.DRAFT_CREATED
                action = "draft_created"

            await record_contact_log(
                db,
                user_id=effective_user_id,
                email=updated.email,
                action=action,
                run_id=run_id,
                lead_id=updated.lead_id,
            )
            updated.error = None
            logger.info(
                "Lead %s completed action=%s draft_id=%s",
                updated.lead_id,
                action,
                draft_id,
            )
        except Exception as exc:
            updated.status = LeadStatus.SEND_FAILED
            updated.error = f"Mail MCP error: {format_exception_detail(exc)}"
            logger.warning("Lead %s send failed: %s", updated.lead_id, format_exception_detail(exc))

    return updated


async def send_lead(
    lead: Lead,
    send_mode: Literal["draft", "send"],
    resumes: list[ResumeInfo],
    db: AsyncSession | None = None,
    user_id: UUID | None = None,
    run_id: UUID | None = None,
) -> Lead:
    """Create a Mail MCP draft (or send), enforcing suppression, cooldown, and daily quotas."""
    with log_context(
        run_id=str(run_id) if run_id else None,
        lead_id=lead.lead_id,
    ):
        updated = lead.model_copy(deep=True)

        for check_fn in PRE_SEND_CHECKS:
            failure = check_fn(updated, send_mode)
            if failure:
                updated.status = LeadStatus.SEND_FAILED
                updated.error = failure
                return updated

        if db is not None:
            return await _run_send_with_session(db, updated, send_mode, resumes, user_id, run_id)

        from app.services import run_runner

        factory = run_runner.get_run_session_factory()
        async with factory() as owned_db:
            return await _run_send_with_session(
                owned_db, updated, send_mode, resumes, user_id, run_id
            )
