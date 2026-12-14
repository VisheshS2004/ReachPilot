"""Background graph runner, SSE event broker, and Run/Lead persistence helpers."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.build_graph import build_graph
from app.agent.checkpointer import get_checkpointer
from app.agent.state import (
    AgentState,
    EmailDraft,
    HookItem,
    Lead,
    LeadInput,
    LeadProfile,
    LeadStatus,
)
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.logging import log_context
from app.models.lead import LeadRecord
from app.models.run import Run

logger = logging.getLogger(__name__)


def get_run_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the async session factory used by background run tasks (overridable in tests)."""
    return async_session_factory


class RunEventBroker:
    """In-memory per-run SSE event buffer and live subscriber broadcaster."""

    def __init__(self) -> None:
        self._history: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        self._subscribers: dict[str, list[asyncio.Queue[tuple[str, dict[str, Any]] | None]]] = {}
        self._closed: set[str] = set()

    def publish(self, run_id: UUID | str, event: str, data: dict[str, Any]) -> None:
        """Record an event in the run history and broadcast to active SSE subscribers."""
        key = str(run_id)
        item = (event, data)
        self._history.setdefault(key, []).append(item)
        for queue in list(self._subscribers.get(key, [])):
            queue.put_nowait(item)

    def finish(self, run_id: UUID | str) -> None:
        """Mark a run stream closed and notify subscribers to terminate."""
        key = str(run_id)
        self._closed.add(key)
        for queue in list(self._subscribers.get(key, [])):
            queue.put_nowait(None)

    def reset_for_resume(self, run_id: UUID | str) -> None:
        """Re-open stream status when resuming an interrupted run."""
        self._closed.discard(str(run_id))

    @asynccontextmanager
    async def subscribe(
        self,
        run_id: UUID | str,
    ) -> AsyncIterator[
        tuple[list[tuple[str, dict[str, Any]]], asyncio.Queue[tuple[str, dict[str, Any]] | None]]
    ]:
        """Atomically capture buffered events and subscribe to subsequent updates."""
        key = str(run_id)
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
        history = list(self._history.get(key, []))
        self._subscribers.setdefault(key, []).append(queue)
        if key in self._closed:
            queue.put_nowait(None)
        try:
            yield history, queue
        finally:
            subs = self._subscribers.get(key, [])
            if queue in subs:
                subs.remove(queue)


event_broker = RunEventBroker()
_background_tasks: set[asyncio.Task[Any]] = set()


def track_background_task(task: asyncio.Task[Any]) -> None:
    """Hold a strong reference to background tasks until completion."""
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _derive_email_source(lead: Lead) -> str | None:
    if lead.email_status == "user_provided":
        return "user"
    if lead.email_status == "manual":
        return "manual"
    if lead.email_status in {"verified", "risky", "not_found"}:
        return "api"
    return None


async def upsert_lead_record(db: AsyncSession, run_id: UUID, lead: Lead) -> LeadRecord:
    """Insert or update a LeadRecord row from a LangGraph Lead model."""
    res = await db.execute(select(LeadRecord).where(LeadRecord.id == lead.lead_id))
    row = res.scalar_one_or_none()
    if row is None:
        row = LeadRecord(id=lead.lead_id, run_id=run_id, url=lead.url)
        db.add(row)

    row.url = lead.url
    row.user_name = lead.input.name
    row.user_company = lead.input.company
    row.user_title = lead.input.title
    row.user_email = lead.input.email
    row.user_notes = lead.input.notes
    row.profile = lead.profile.model_dump()
    row.email = lead.email
    row.email_status = lead.email_status
    row.email_provider = lead.email_provider
    row.email_source = _derive_email_source(lead)
    row.manual_lookup_url = lead.manual_lookup_url
    row.person = lead.person
    row.status = str(lead.status.value)
    row.skip_reason = lead.skip_reason
    row.selected_resume_id = lead.selected_resume_id
    row.resume_reason = lead.resume_reason
    row.resume_confidence = lead.resume_confidence
    row.hooks = [h.model_dump() for h in lead.hooks]
    row.subject = lead.draft.subject if lead.draft else None
    row.body = lead.draft.body if lead.draft else None
    row.critique_notes = list(lead.critique_issues) if lead.critique_issues else []
    row.error = lead.error
    row.mail_draft_id = lead.mail_draft_id
    row.sent_at = lead.sent_at
    row.updated_at = datetime.now(UTC)
    return row


def lead_record_to_lead(row: LeadRecord) -> Lead:
    """Reconstruct a LangGraph Lead model from a persisted LeadRecord row."""
    profile = LeadProfile(**row.profile) if isinstance(row.profile, dict) else LeadProfile()
    hooks = [HookItem(**h) for h in (row.hooks or []) if isinstance(h, dict)]
    draft = (
        EmailDraft(subject=row.subject, body=row.body)
        if row.subject is not None and row.body is not None
        else None
    )
    return Lead(
        lead_id=row.id,
        input=LeadInput(
            url=row.url,
            name=row.user_name,
            company=row.user_company,
            title=row.user_title,
            email=row.user_email,
            notes=row.user_notes,
        ),
        url=row.url,
        email=row.email,
        email_status=row.email_status,  # type: ignore[arg-type]
        email_provider=row.email_provider,
        manual_lookup_url=row.manual_lookup_url,
        person=row.person,
        profile=profile,
        status=LeadStatus(row.status),
        skip_reason=row.skip_reason,
        error=row.error,
        selected_resume_id=row.selected_resume_id,
        resume_reason=row.resume_reason,
        resume_confidence=row.resume_confidence,
        hooks=hooks,
        draft=draft,
        critique_issues=list(row.critique_notes or []),
        critique_notes="; ".join(row.critique_notes or []) or None,
        mail_draft_id=row.mail_draft_id,
        sent_at=row.sent_at,
    )


async def _persist_and_emit(
    session_factory_fn: Callable[[], async_sessionmaker[AsyncSession]],
    run_id: UUID,
    node_name: str,
    lead: Lead,
) -> None:
    factory = session_factory_fn()
    async with factory() as db:
        await upsert_lead_record(db, run_id, lead)
        await db.commit()
    event_broker.publish(
        run_id,
        "lead_update",
        {"lead_id": lead.lead_id, "node": node_name, "status": str(lead.status.value)},
    )


async def _consume_graph_stream(
    run_id: UUID,
    stream_input: Any,
    session_factory_fn: Callable[[], async_sessionmaker[AsyncSession]],
) -> None:
    graph = build_graph(checkpointer=get_checkpointer())

    async def _on_lead_node(node_name: str, lead: Lead) -> None:
        await _persist_and_emit(session_factory_fn, run_id, node_name, lead)

    config: dict[str, Any] = {
        "configurable": {
            "thread_id": str(run_id),
            "on_lead_node": _on_lead_node,
        }
    }

    async for chunk in graph.astream(stream_input, config=config, stream_mode="updates"):
        if not isinstance(chunk, dict):
            continue
        for node_name, node_output in chunk.items():
            if node_name in {"__interrupt__", "process_profile"}:
                continue
            if isinstance(node_output, dict) and isinstance(node_output.get("leads"), dict):
                for lead in node_output["leads"].values():
                    await _persist_and_emit(session_factory_fn, run_id, node_name, lead)

    snapshot = await graph.aget_state({"configurable": {"thread_id": str(run_id)}})
    factory = session_factory_fn()
    async with factory() as db:
        res = await db.execute(select(Run).where(Run.id == run_id))
        run_row = res.scalar_one()
        if snapshot.next:
            run_row.status = "awaiting_review"
            await db.commit()
            event_broker.publish(run_id, "awaiting_review", {"run_id": str(run_id)})
        else:
            run_row.status = "completed"
            run_row.completed_at = datetime.now(UTC)
            await db.commit()
            event_broker.publish(run_id, "run_completed", {"run_id": str(run_id)})
            event_broker.finish(run_id)


async def _mark_run_failed(
    factory: async_sessionmaker[AsyncSession],
    run_id: UUID,
    detail: str,
) -> None:
    async with factory() as db:
        res = await db.execute(select(Run).where(Run.id == run_id))
        run_row = res.scalar_one_or_none()
        if run_row is not None:
            run_row.status = "failed"
            run_row.completed_at = datetime.now(UTC)
            await db.commit()
    event_broker.publish(run_id, "error", {"run_id": str(run_id), "detail": detail})
    event_broker.finish(run_id)


async def start_run_execution(
    run_id: UUID,
    initial_state: AgentState,
    session_factory_fn: Callable[[], async_sessionmaker[AsyncSession]] | None = None,
) -> None:
    """Execute a new run in the background with run timeout, streaming updates to DB and SSE."""
    fn = session_factory_fn or get_run_session_factory
    factory = fn()
    with log_context(run_id=str(run_id)):
        event_broker.publish(run_id, "run_started", {"run_id": str(run_id)})
        try:
            await asyncio.wait_for(
                _consume_graph_stream(run_id, initial_state, fn),
                timeout=settings.RUN_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            detail = f"Run timed out after {settings.RUN_TIMEOUT_SECONDS}s."
            logger.error("Run %s timed out after %ss", run_id, settings.RUN_TIMEOUT_SECONDS)
            await _mark_run_failed(factory, run_id, detail)
        except Exception as exc:
            logger.exception("Run %s failed: %s", run_id, exc)
            await _mark_run_failed(factory, run_id, f"{type(exc).__name__}: {exc}")


async def resume_run_review(
    run_id: UUID,
    decisions: list[dict[str, Any]],
    session_factory_fn: Callable[[], async_sessionmaker[AsyncSession]] | None = None,
    send_mode: str | None = None,
) -> None:
    """Resume an awaiting_review run with reviewer decisions using Command(resume=...)."""
    event_broker.reset_for_resume(run_id)
    fn = session_factory_fn or get_run_session_factory
    factory = fn()
    async with factory() as db:
        res = await db.execute(select(Run).where(Run.id == run_id))
        run_row = res.scalar_one()
        run_row.status = "running"
        if send_mode in {"draft", "send"}:
            run_row.send_mode = send_mode
        await db.commit()

    resume_payload: dict[str, Any] = {"decisions": decisions}
    if send_mode in {"draft", "send"}:
        resume_payload["send_mode"] = send_mode

    with log_context(run_id=str(run_id)):
        try:
            await asyncio.wait_for(
                _consume_graph_stream(
                    run_id,
                    Command(resume=resume_payload),
                    fn,
                ),
                timeout=settings.RUN_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            detail = f"Run review resume timed out after {settings.RUN_TIMEOUT_SECONDS}s."
            logger.error("Resume for run %s timed out", run_id)
            await _mark_run_failed(factory, run_id, detail)
            raise TimeoutError(detail) from exc
        except Exception as exc:
            logger.exception("Resume for run %s failed: %s", run_id, exc)
            await _mark_run_failed(factory, run_id, f"{type(exc).__name__}: {exc}")
            raise
