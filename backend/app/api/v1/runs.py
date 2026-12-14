"""Runs, SSE event streaming, human review, lead regeneration, and late-lead endpoints."""

import asyncio
import json
from typing import Annotated
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.agent.build_graph import build_graph, build_lead_subgraph
from app.agent.checkpointer import get_checkpointer
from app.agent.resumes import load_user_resumes
from app.agent.state import AgentState, EmailDraft, LeadInput, LeadStatus
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user_id
from app.models.lead import LeadRecord
from app.models.run import Run
from app.schemas.run import (
    LateApproveRequest,
    LeadEmailUpdateRequest,
    LeadResponse,
    RegenerateRequest,
    ReviewRequest,
    RunCreate,
    RunCreatedResponse,
    RunDetailResponse,
    RunSummaryResponse,
)
from app.services import run_runner
from app.services.run_runner import (
    event_broker,
    lead_record_to_lead,
    resume_run_review,
    start_run_execution,
    track_background_task,
    upsert_lead_record,
)
from app.services.send_service import send_lead

router = APIRouter(prefix="/runs", tags=["runs"])


async def _get_user_run_or_404(db: AsyncSession, run_id: UUID, user_id: UUID) -> Run:
    res = await db.execute(select(Run).where(Run.id == run_id, Run.user_id == user_id))
    run_row = res.scalar_one_or_none()
    if run_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    return run_row


async def _get_run_lead_or_404(db: AsyncSession, run_id: UUID, lead_id: str) -> LeadRecord:
    res = await db.execute(
        select(LeadRecord).where(LeadRecord.run_id == run_id, LeadRecord.id == lead_id)
    )
    row = res.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")
    return row


async def _build_run_detail(db: AsyncSession, run_row: Run) -> RunDetailResponse:
    leads_res = await db.execute(
        select(LeadRecord).where(LeadRecord.run_id == run_row.id).order_by(LeadRecord.id)
    )
    leads = [LeadResponse.model_validate(item) for item in leads_res.scalars().all()]
    summary = RunSummaryResponse.model_validate(run_row)
    return RunDetailResponse(**summary.model_dump(), leads=leads)


@router.post("", response_model=RunCreatedResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_run(
    payload: RunCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> RunCreatedResponse:
    """Create a new outreach run and start the LangGraph pipeline in the background."""
    if payload.send_mode == "send" and not settings.ALLOW_SEND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="send_mode='send' is disabled while ALLOW_SEND=false.",
        )

    resumes = await load_user_resumes(db, user_id)
    if not resumes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Upload at least one resume before starting a run.",
        )

    run_id = uuid4()
    run_row = Run(
        id=run_id,
        user_id=user_id,
        role=payload.role.strip(),
        job_description=payload.job_description,
        tone=payload.tone,
        resume_mode=payload.resume_mode,
        pinned_resume_id=payload.pinned_resume_id,
        status="running",
        send_mode=payload.send_mode,
    )
    db.add(run_row)
    await db.commit()

    initial_state: AgentState = {
        "run_id": str(run_id),
        "role": run_row.role,
        "job_description": run_row.job_description,
        "tone": run_row.tone,
        "resume_mode": payload.resume_mode,
        "pinned_resume_id": str(payload.pinned_resume_id) if payload.pinned_resume_id else None,
        "send_mode": payload.send_mode,
        "resumes": resumes,
        "lead_inputs": [LeadInput(**item.model_dump()) for item in payload.leads],
        "leads": {},
    }

    task = asyncio.create_task(
        start_run_execution(
            run_id,
            initial_state,
            session_factory_fn=run_runner.get_run_session_factory,
        )
    )
    track_background_task(task)
    return RunCreatedResponse(run_id=run_id)


@router.get("", response_model=list[RunSummaryResponse])
async def list_runs(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> list[Run]:
    """List all outreach runs for the current user."""
    res = await db.execute(
        select(Run).where(Run.user_id == user_id).order_by(Run.created_at.desc())
    )
    return list(res.scalars().all())


@router.get("/{run_id}", response_model=RunDetailResponse)
async def get_run(
    run_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> RunDetailResponse:
    """Fetch a single run with all persisted leads."""
    run_row = await _get_user_run_or_404(db, run_id, user_id)
    return await _build_run_detail(db, run_row)


@router.get("/{run_id}/events")
async def stream_run_events(
    run_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> EventSourceResponse:
    """Stream Server-Sent Events for a run starting with a snapshot event."""
    run_row = await _get_user_run_or_404(db, run_id, user_id)
    snapshot = await _build_run_detail(db, run_row)

    async def _event_generator():
        yield {
            "event": "snapshot",
            "data": snapshot.model_dump_json(),
        }
        if snapshot.status in {"completed", "failed"}:
            terminal = "run_completed" if snapshot.status == "completed" else "error"
            yield {
                "event": terminal,
                "data": json.dumps({"run_id": str(run_id)}),
            }
            return

        async with event_broker.subscribe(run_id) as (buffered, queue):
            for ev_name, ev_data in buffered:
                yield {"event": ev_name, "data": json.dumps(ev_data)}
                if ev_name in {"run_completed", "error"}:
                    return

            while True:
                item = await queue.get()
                if item is None:
                    break
                ev_name, ev_data = item
                yield {"event": ev_name, "data": json.dumps(ev_data)}
                if ev_name in {"run_completed", "error"}:
                    break

    return EventSourceResponse(_event_generator())


@router.post("/{run_id}/review", response_model=RunDetailResponse)
async def submit_review(
    run_id: UUID,
    payload: ReviewRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> RunDetailResponse:
    """Resume an interrupted run with approve/skip reviewer decisions."""
    run_row = await _get_user_run_or_404(db, run_id, user_id)
    if run_row.status != "awaiting_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Run is in status '{run_row.status}', not awaiting_review.",
        )

    leads_res = await db.execute(select(LeadRecord).where(LeadRecord.run_id == run_id))
    leads_by_id = {row.id: row for row in leads_res.scalars().all()}

    for decision in payload.decisions:
        if decision.action == "approve":
            lead_row = leads_by_id.get(decision.lead_id)
            if (
                lead_row is not None
                and lead_row.email_status == "risky"
                and not decision.acknowledge_risky
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=(
                        f"Lead '{decision.lead_id}' has risky email status and requires "
                        "acknowledge_risky=true to approve."
                    ),
                )

    if payload.send_mode == "send" and not settings.ALLOW_SEND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="send_mode='send' is disabled while ALLOW_SEND=false.",
        )

    await resume_run_review(
        run_id,
        [d.model_dump() for d in payload.decisions],
        session_factory_fn=run_runner.get_run_session_factory,
        send_mode=payload.send_mode,
    )

    db.expire_all()
    await db.refresh(run_row)
    return await _build_run_detail(db, run_row)


@router.post("/{run_id}/leads/{lead_id}/regenerate", response_model=LeadResponse)
async def regenerate_lead_draft(
    run_id: UUID,
    lead_id: str,
    payload: RegenerateRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> LeadResponse:
    """Regenerate a drafted or needs_attention lead via select_resume or draft_email."""
    run_row = await _get_user_run_or_404(db, run_id, user_id)
    lead_row = await _get_run_lead_or_404(db, run_id, lead_id)
    if lead_row.status not in {LeadStatus.DRAFTED, LeadStatus.NEEDS_ATTENTION}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot regenerate lead in status '{lead_row.status}'.",
        )

    resumes = await load_user_resumes(db, user_id)
    lead = lead_record_to_lead(lead_row)
    lead.status = LeadStatus.PROFILE_READY
    lead.revision_count = 0
    lead.critique_issues = []
    lead.critique_notes = None

    if payload.resume_id:
        lead.selected_resume_id = payload.resume_id
        entry = "draft_email"
    else:
        entry = "select_resume"

    sub = build_lead_subgraph(entry=entry)
    result = await sub.ainvoke(
        {
            "lead": lead,
            "role": run_row.role,
            "job_description": run_row.job_description,
            "tone": run_row.tone,
            "resume_mode": run_row.resume_mode,
            "pinned_resume_id": (
                str(run_row.pinned_resume_id) if run_row.pinned_resume_id else None
            ),
            "instruction": payload.instruction,
            "resumes": resumes,
        }
    )
    updated_lead = result["lead"]
    saved_row = await upsert_lead_record(db, run_id, updated_lead)
    await db.commit()
    await db.refresh(saved_row)

    # Keep checkpointed graph state synchronized so subsequent review resume uses regenerated draft
    try:
        graph = build_graph(checkpointer=get_checkpointer())
        await graph.aupdate_state(
            {"configurable": {"thread_id": str(run_id)}},
            {"leads": {updated_lead.lead_id: updated_lead}},
            as_node="join_profiles",
        )
    except Exception:
        pass

    event_broker.publish(
        run_id,
        "lead_update",
        {
            "lead_id": updated_lead.lead_id,
            "node": "regenerate",
            "status": str(updated_lead.status.value),
        },
    )
    return LeadResponse.model_validate(saved_row)


@router.post("/{run_id}/leads/{lead_id}/email", response_model=LeadResponse)
async def supply_lead_email_or_details(
    run_id: UUID,
    lead_id: str,
    payload: LeadEmailUpdateRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> LeadResponse:
    """Supply email/profile details for a needs_email or needs_details lead and re-run."""
    run_row = await _get_user_run_or_404(db, run_id, user_id)
    lead_row = await _get_run_lead_or_404(db, run_id, lead_id)
    if lead_row.status not in {LeadStatus.NEEDS_EMAIL, LeadStatus.NEEDS_DETAILS}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Lead is in status '{lead_row.status}', not needs_email or needs_details.",
        )

    lead = lead_record_to_lead(lead_row)
    if payload.email is not None:
        try:
            validated = validate_email(payload.email.strip(), check_deliverability=False)
        except EmailNotValidError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid email address: {exc}",
            ) from exc
        lead.email = validated.normalized
        lead.input.email = validated.normalized
        lead.email_status = "user_provided"
        lead.email_provider = "user"
        lead.skip_reason = None

    if payload.name is not None:
        lead.input.name = payload.name.strip() or None
    if payload.company is not None:
        lead.input.company = payload.company.strip() or None
    if payload.title is not None:
        lead.input.title = payload.title.strip() or None
    if payload.notes is not None:
        lead.input.notes = payload.notes.strip() or None

    if not lead.email:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A valid email address is required before drafting.",
        )

    lead.status = LeadStatus.PENDING
    lead.skip_reason = None
    lead.error = None
    lead.revision_count = 0
    lead.critique_issues = []

    resumes = await load_user_resumes(db, user_id)
    sub = build_lead_subgraph(entry="build_profile")
    result = await sub.ainvoke(
        {
            "lead": lead,
            "role": run_row.role,
            "job_description": run_row.job_description,
            "tone": run_row.tone,
            "resume_mode": run_row.resume_mode,
            "pinned_resume_id": (
                str(run_row.pinned_resume_id) if run_row.pinned_resume_id else None
            ),
            "resumes": resumes,
        }
    )
    updated_lead = result["lead"]
    saved_row = await upsert_lead_record(db, run_id, updated_lead)
    await db.commit()
    await db.refresh(saved_row)

    event_broker.publish(
        run_id,
        "lead_update",
        {
            "lead_id": updated_lead.lead_id,
            "node": "late_email",
            "status": str(updated_lead.status.value),
        },
    )
    return LeadResponse.model_validate(saved_row)


@router.post("/{run_id}/leads/{lead_id}/approve", response_model=LeadResponse)
async def approve_late_lead(
    run_id: UUID,
    lead_id: str,
    payload: LateApproveRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user_id)],
) -> LeadResponse:
    """Approve and draft/send a late lead after the main run has completed."""
    run_row = await _get_user_run_or_404(db, run_id, user_id)
    if run_row.status == "awaiting_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Run is still awaiting_review; use POST /runs/{id}/review instead.",
        )
    if run_row.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot approve late lead while run status is '{run_row.status}'.",
        )

    lead_row = await _get_run_lead_or_404(db, run_id, lead_id)
    if lead_row.email_status == "risky" and not payload.acknowledge_risky:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Risky email requires acknowledge_risky=true.",
        )

    lead = lead_record_to_lead(lead_row)
    if payload.resume_id is not None:
        lead.selected_resume_id = payload.resume_id
    if lead.draft is not None and (payload.subject is not None or payload.body is not None):
        subj = payload.subject if payload.subject is not None else lead.draft.subject
        body = payload.body if payload.body is not None else lead.draft.body
        lead.draft = EmailDraft(subject=subj.strip(), body=body.strip())
    elif payload.subject is not None and payload.body is not None:
        lead.draft = EmailDraft(subject=payload.subject.strip(), body=payload.body.strip())

    if payload.send_mode == "send" and not settings.ALLOW_SEND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="send_mode='send' is disabled while ALLOW_SEND=false.",
        )

    resumes = await load_user_resumes(db, user_id)
    send_mode = payload.send_mode or ("send" if run_row.send_mode == "send" else "draft")
    sent_lead = await send_lead(
        lead,
        send_mode=send_mode,
        resumes=resumes,
        db=db,
        user_id=user_id,
        run_id=run_id,
    )
    saved_row = await upsert_lead_record(db, run_id, sent_lead)
    await db.commit()
    await db.refresh(saved_row)

    event_broker.publish(
        run_id,
        "lead_update",
        {
            "lead_id": sent_lead.lead_id,
            "node": "late_approve",
            "status": str(sent_lead.status.value),
        },
    )
    return LeadResponse.model_validate(saved_row)
