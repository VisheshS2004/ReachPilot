"""Part 8 tests: reliability, safety, credits, retention, observability, and security."""

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import llm as llm_module
from app.agent.build_graph import build_graph
from app.agent.mcp_client import set_tools_cache
from app.agent.nodes import select_resume as select_resume_mod
from app.agent.nodes.common import call_with_retries
from app.agent.state import (
    AgentState,
    EmailDraft,
    Lead,
    LeadInput,
    LeadProfile,
    LeadStatus,
    ResumeInfo,
)
from app.api.v1 import health as health_mod
from app.core.config import settings
from app.core.logging import RedactingContextFilter, StructuredFormatter, log_context
from app.core.rate_limit import reset_rate_limiter
from app.models.contact_log import ContactLog
from app.models.email_cache import EmailLookupCache
from app.models.lead import LeadRecord
from app.models.run import Run
from app.services.maintenance import purge_expired_email_cache, purge_old_profile_data
from app.services.send_service import send_lead
from app.services.storage import LocalStorage


class _GraphDummyLLM:
    def with_structured_output(self, schema: type[Any]) -> "_GraphDummyLLM":
        self._schema = schema
        return self

    async def ainvoke(self, prompt: Any) -> Any:
        name = self._schema.__name__
        if name == "SelectResumeOutput":
            return self._schema(
                resume_id="00000000-0000-0000-0000-000000000111",
                reason="Strong backend match",
                confidence=0.92,
            )
        if name == "PersonalizeOutput":
            return self._schema(hooks=[])
        if name == "EmailDraft":
            return self._schema(
                subject="Backend Engineer inquiry",
                body="Hi Jane, reaching out about Backend Engineer. Attached is my resume.",
            )
        if name == "CritiqueOutput":
            return self._schema(passed=True, issues=[])
        raise ValueError(f"Unexpected schema {name}")


def _sample_resume() -> ResumeInfo:
    return ResumeInfo(
        id=uuid4(),
        label="Backend",
        candidate_name="Alex Dev",
        summary="Distributed Python backend engineer.",
        skills=["Python", "FastAPI"],
        domains=["SaaS"],
        is_default=True,
        file_path=None,
        text="Alex Dev - Python FastAPI backend systems.",
    )


def _sample_send_lead(email: str = "jane@acme.com", lead_id: str = "lead-1") -> Lead:
    return Lead(
        lead_id=lead_id,
        input=LeadInput(url="https://www.linkedin.com/in/jane-doe", name="Jane Doe"),
        url="https://www.linkedin.com/in/jane-doe",
        email=email,
        email_status="user_provided",
        email_provider="user",
        profile=LeadProfile(name="Jane Doe", first_name="Jane", company="Acme"),
        status=LeadStatus.APPROVED,
        selected_resume_id="res-1",
        draft=EmailDraft(
            subject="Quick note",
            body="Hi Jane, I attached my resume for the Backend Engineer role.",
        ),
    )


@pytest.fixture(autouse=True)
def _cleanup_caches() -> None:
    set_tools_cache(None)
    reset_rate_limiter()


async def test_call_with_retries_timeout_and_jitter() -> None:
    attempts = 0

    async def _slow() -> str:
        nonlocal attempts
        attempts += 1
        import asyncio

        await asyncio.sleep(0.2)
        return "never"

    with pytest.raises(TimeoutError):
        await call_with_retries(
            _slow,
            max_retries=1,
            backoff_seconds=0.01,
            timeout_seconds=0.02,
            jitter_ratio=0.5,
        )
    assert attempts == 2


async def test_per_lead_failure_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    monkeypatch.setattr(llm_module, "get_llm", lambda **kwargs: _GraphDummyLLM())

    @tool
    async def find_email(linkedin_url: str, **kwargs: Any) -> dict[str, Any]:
        """Mock find_email tool."""
        return {
            "email": "ok@example.com",
            "status": "verified",
            "provider": "mock",
            "person": {"full_name": "Jane Good", "title": "VP Eng", "company": "GoodCo"},
        }

    @tool
    async def get_profile(linkedin_url: str) -> dict[str, Any]:
        """Mock get_profile tool."""
        return {"found": False, "source": "manual", "reason": "disabled"}

    set_tools_cache([find_email, get_profile])

    original_select = select_resume_mod.select_resume

    async def _failing_select(state: Any) -> dict[str, Lead]:
        if "explode" in state["lead"].url:
            raise RuntimeError("boom inside node")
        return await original_select(state)

    # Patch the already-imported node reference inside build_graph module
    from app.agent import build_graph as build_graph_mod

    monkeypatch.setattr(build_graph_mod, "select_resume", _failing_select)

    graph = build_graph(checkpointer=MemorySaver())
    resume = _sample_resume()
    state: AgentState = {
        "run_id": str(uuid4()),
        "role": "Backend Engineer",
        "job_description": None,
        "tone": "professional",
        "resume_mode": "pinned",
        "pinned_resume_id": str(resume.id),
        "resumes": [resume],
        "lead_inputs": [
            LeadInput(url="https://www.linkedin.com/in/explode-lead", name="Boom"),
            LeadInput(url="https://www.linkedin.com/in/good-lead", name="Jane Good"),
        ],
        "leads": {},
    }
    result = await graph.ainvoke(state, config={"configurable": {"thread_id": "isolation-test"}})
    leads_by_url = {lead.url: lead for lead in result["leads"].values()}
    failed_lead = leads_by_url["https://www.linkedin.com/in/explode-lead"]
    assert failed_lead.status == LeadStatus.FAILED
    assert "boom inside node" in (failed_lead.error or "")
    assert leads_by_url["https://www.linkedin.com/in/good-lead"].status == LeadStatus.DRAFTED


async def test_do_not_contact_api_and_blocks_user_provided_email(
    client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    # 1) Add exact email and domain entries via API
    r1 = await client.post(
        "/api/v1/do-not-contact",
        json={"value": "Blocked@User.com", "reason": "Opted out"},
    )
    assert r1.status_code == 201
    assert r1.json()["entry_type"] == "email"
    assert r1.json()["value"] == "blocked@user.com"

    dup = await client.post("/api/v1/do-not-contact", json={"value": "blocked@user.com"})
    assert dup.status_code == 409

    bad = await client.post("/api/v1/do-not-contact", json={"value": "notadomain"})
    assert bad.status_code == 422

    r2 = await client.post(
        "/api/v1/do-not-contact",
        json={"value": "https://suppressed.io/about", "entry_type": "domain"},
    )
    assert r2.status_code == 201
    assert r2.json()["entry_type"] == "domain"
    assert r2.json()["value"] == "suppressed.io"

    listed = await client.get("/api/v1/do-not-contact")
    assert listed.status_code == 200
    assert len(listed.json()) == 2

    # 2) Mock Mail MCP tool and assert send_lead blocks BOTH email and domain (user_provided too)
    called = False

    @tool
    async def create_draft(
        to: str, subject: str, body: str, attachment_paths: list[str] | None = None
    ) -> dict[str, Any]:
        """Mock create_draft."""
        nonlocal called
        called = True
        return {"draft_id": "d1"}

    set_tools_cache([create_draft])

    blocked_email_outcome = await send_lead(
        _sample_send_lead(email="blocked@user.com", lead_id="l-email"),
        send_mode="draft",
        resumes=[],
        db=db_session,
        user_id=settings.DEV_USER_ID,
    )
    assert blocked_email_outcome.status == LeadStatus.SKIPPED
    assert "do-not-contact" in (blocked_email_outcome.skip_reason or "").lower()

    blocked_domain_outcome = await send_lead(
        _sample_send_lead(email="alice@suppressed.io", lead_id="l-domain"),
        send_mode="draft",
        resumes=[],
        db=db_session,
        user_id=settings.DEV_USER_ID,
    )
    assert blocked_domain_outcome.status == LeadStatus.SKIPPED
    assert "suppressed.io" in (blocked_domain_outcome.skip_reason or "")
    assert called is False

    # 3) Delete entry via API
    del_resp = await client.delete(f"/api/v1/do-not-contact/{r1.json()['id']}")
    assert del_resp.status_code == 204


async def test_contact_cooldown_skips_recently_contacted_and_daily_limit(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "CONTACT_COOLDOWN_DAYS", 30)
    monkeypatch.setattr(settings, "MAX_EMAILS_PER_DAY", 2)

    # Insert 1 recent contact log (within 30d) + 1 expired contact log (45d ago)
    now = datetime.now(UTC)
    db_session.add(
        ContactLog(
            user_id=settings.DEV_USER_ID,
            email="recent@company.com",
            domain="company.com",
            action="draft_created",
            created_at=now - timedelta(days=5),
        )
    )
    db_session.add(
        ContactLog(
            user_id=settings.DEV_USER_ID,
            email="old@company.com",
            domain="company.com",
            action="sent",
            created_at=now - timedelta(days=45),
        )
    )
    await db_session.commit()

    drafts_created: list[str] = []

    @tool
    async def create_draft(
        to: str, subject: str, body: str, attachment_paths: list[str] | None = None
    ) -> dict[str, Any]:
        """Mock create_draft."""
        drafts_created.append(to)
        return {"draft_id": f"draft-{len(drafts_created)}"}

    set_tools_cache([create_draft])

    # Cooldown skip
    res_recent = await send_lead(
        _sample_send_lead(email="recent@company.com", lead_id="l1"),
        send_mode="draft",
        resumes=[],
        db=db_session,
        user_id=settings.DEV_USER_ID,
    )
    assert res_recent.status == LeadStatus.SKIPPED
    assert "cooldown" in (res_recent.skip_reason or "").lower()

    # Old contact > 30d succeeds (1/2 used today)
    res_old = await send_lead(
        _sample_send_lead(email="old@company.com", lead_id="l2"),
        send_mode="draft",
        resumes=[],
        db=db_session,
        user_id=settings.DEV_USER_ID,
    )
    assert res_old.status == LeadStatus.DRAFT_CREATED

    # Second send today succeeds (2/2 used today)
    res_second = await send_lead(
        _sample_send_lead(email="second@company.com", lead_id="l2b"),
        send_mode="draft",
        resumes=[],
        db=db_session,
        user_id=settings.DEV_USER_ID,
    )
    assert res_second.status == LeadStatus.DRAFT_CREATED
    assert drafts_created == ["old@company.com", "second@company.com"]

    # Check GET /api/v1/config reports remaining=0 (2 used today)
    cfg = await client.get("/api/v1/config")
    assert cfg.status_code == 200
    assert cfg.json()["max_emails_per_day"] == 2
    assert cfg.json()["emails_used_today"] == 2
    assert cfg.json()["emails_remaining_today"] == 0

    # Daily limit blocks the next recipient
    res_capped = await send_lead(
        _sample_send_lead(email="fresh@another.io", lead_id="l3"),
        send_mode="draft",
        resumes=[],
        db=db_session,
        user_id=settings.DEV_USER_ID,
    )
    assert res_capped.status == LeadStatus.SKIPPED
    assert "daily email limit" in (res_capped.skip_reason or "").lower()


async def test_graph_cannot_reach_send_email_without_approved_human_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    monkeypatch.setattr(llm_module, "get_llm", lambda **kwargs: _GraphDummyLLM())

    send_called = False

    @tool
    async def create_draft(
        to: str, subject: str, body: str, attachment_paths: list[str] | None = None
    ) -> dict[str, Any]:
        """Mock create_draft."""
        nonlocal send_called
        send_called = True
        return {"draft_id": "should-never-happen"}

    set_tools_cache([create_draft])
    graph = build_graph(checkpointer=MemorySaver())
    resume = _sample_resume()
    config = {"configurable": {"thread_id": "human-review-gate"}}

    state: AgentState = {
        "run_id": str(uuid4()),
        "role": "Backend Engineer",
        "job_description": None,
        "tone": "professional",
        "resume_mode": "pinned",
        "pinned_resume_id": str(resume.id),
        "resumes": [resume],
        "lead_inputs": [
            LeadInput(
                url="https://www.linkedin.com/in/jane-doe",
                name="Jane Doe",
                company="Acme",
                email="jane@acme.com",
            )
        ],
        "leads": {},
    }

    await graph.ainvoke(state, config=config)
    snap = await graph.aget_state(config)
    assert snap.next == ("human_review",)
    assert send_called is False

    # Resume with skip -> must NOT call send_email / create_draft
    lead_id = next(iter(snap.values["leads"].keys()))
    final = await graph.ainvoke(
        Command(resume={"decisions": [{"lead_id": lead_id, "action": "skip"}]}),
        config=config,
    )
    assert send_called is False
    assert final["leads"][lead_id].status == LeadStatus.SKIPPED


async def test_usage_endpoint_80_percent_warning(client: AsyncClient) -> None:
    @tool
    async def get_credit_usage() -> list[dict[str, Any]]:
        """Mock credit usage."""
        return [
            {"provider": "prospeo", "month": "2026-12", "used": 85, "limit": 100, "remaining": 15},
            {"provider": "hunter", "month": "2026-12", "used": 10, "limit": 50, "remaining": 40},
        ]

    set_tools_cache([get_credit_usage])
    resp = await client.get("/api/v1/usage")
    assert resp.status_code == 200
    items = {item["provider"]: item for item in resp.json()}
    assert items["prospeo"]["percent_used"] == 85.0
    assert "above 80%" in (items["prospeo"]["warning"] or "")
    assert items["hunter"]["percent_used"] == 20.0
    assert items["hunter"]["warning"] is None


async def test_maintenance_cache_cleanup_and_privacy_retention(db_session: AsyncSession) -> None:
    now = datetime.now(UTC)
    run = Run(
        id=uuid4(),
        user_id=settings.DEV_USER_ID,
        role="Backend",
        tone="formal",
        resume_mode="auto",
        status="completed",
        send_mode="draft",
    )
    db_session.add(run)
    await db_session.flush()

    old_lead = LeadRecord(
        id="old-lead",
        run_id=run.id,
        url="https://www.linkedin.com/in/old-person",
        user_name="Old Name",
        user_company="OldCo",
        user_title="CTO",
        user_email="old@oldco.com",
        user_notes="Sensitive pasted profile text",
        profile={"name": "Old Name"},
        person={"full_name": "Old Name"},
        status="draft_created",
        updated_at=now - timedelta(days=45),
    )
    fresh_lead = LeadRecord(
        id="fresh-lead",
        run_id=run.id,
        url="https://www.linkedin.com/in/fresh-person",
        user_name="Fresh Name",
        user_notes="Recent notes",
        profile={"name": "Fresh Name"},
        status="draft_created",
        updated_at=now - timedelta(days=2),
    )
    expired_cache = EmailLookupCache(
        linkedin_url="https://www.linkedin.com/in/expired",
        email="exp@test.com",
        status="verified",
        provider="hunter",
        created_at=now - timedelta(days=40),
        expires_at=now - timedelta(days=1),
    )
    valid_cache = EmailLookupCache(
        linkedin_url="https://www.linkedin.com/in/valid",
        email="val@test.com",
        status="verified",
        provider="hunter",
        created_at=now - timedelta(days=2),
        expires_at=now + timedelta(days=28),
    )
    db_session.add_all([old_lead, fresh_lead, expired_cache, valid_cache])
    await db_session.commit()

    # 1) Expired cache cleanup removes only expired_cache
    deleted = await purge_expired_email_cache(db_session)
    assert deleted == 1

    # 2) Privacy retention redacts old_lead PII while preserving fresh_lead
    summary = await purge_old_profile_data(db_session, retention_days=30)
    assert summary["leads_redacted"] == 1
    await db_session.refresh(old_lead)
    await db_session.refresh(fresh_lead)
    assert old_lead.profile is None
    assert old_lead.person is None
    assert old_lead.user_notes is None
    assert old_lead.user_email is None
    assert fresh_lead.user_notes == "Recent notes"
    assert fresh_lead.profile == {"name": "Fresh Name"}


def test_structured_logging_redacts_emails_and_includes_ids() -> None:
    flt = RedactingContextFilter()
    fmt = StructuredFormatter("json")

    with log_context(run_id="run-abc", lead_id="lead-xyz"):
        rec = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Sending draft to alice.smith@secret.org for review",
            args=(),
            exc_info=None,
        )
        flt.filter(rec)
        formatted = fmt.format(rec)

    parsed = json.loads(formatted)
    assert parsed["run_id"] == "run-abc"
    assert parsed["lead_id"] == "lead-xyz"
    assert "alice.smith@secret.org" not in parsed["message"]
    assert "a***@secret.org" in parsed["message"]


async def test_health_endpoint_checks_db_mcps_and_llm(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "LLM_MODEL", "openai:gpt-4o-mini")

    async def _all_up(name: str, url: str) -> dict[str, Any]:
        return {"name": name, "ok": True, "status_code": 200}

    monkeypatch.setattr(health_mod, "check_mcp_server", _all_up)
    ok_resp = await client.get("/api/v1/health")
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"]["ok"] is True
    assert set(body["checks"]["mcp_servers"].keys()) == {"profile", "email", "mail"}
    assert body["checks"]["llm"]["configured"] is True

    async def _email_down(name: str, url: str) -> dict[str, Any]:
        return {"name": name, "ok": name != "email", "error": "ConnectError"}

    monkeypatch.setattr(health_mod, "check_mcp_server", _email_down)
    deg_resp = await client.get("/api/v1/health")
    assert deg_resp.status_code == 200
    assert deg_resp.json()["status"] == "degraded"
    assert deg_resp.json()["checks"]["mcp_servers"]["email"]["ok"] is False


async def test_rate_limiting_and_upload_path_traversal(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1) Path traversal prevention in LocalStorage
    storage = LocalStorage(tmp_path / "vault")
    for bad_key in ("../../etc/passwd", "../outside.txt", "/abs/secret.pdf", "..\\win.txt"):
        with pytest.raises(ValueError):
            await storage.save(bad_key, b"data")
        with pytest.raises(ValueError):
            await storage.read(bad_key)
        with pytest.raises(ValueError):
            await storage.delete(bad_key)

    # 2) Upload validation rejects non-PDF signature
    bad_upload = await client.post(
        "/api/v1/resumes",
        data={"label": "Spoofed"},
        files={"file": ("evil.pdf", b"#!/bin/sh\necho pwned", "application/pdf")},
    )
    assert bad_upload.status_code == 400
    assert "signature" in bad_upload.json()["detail"].lower()

    # 3) Sliding-window rate limiter returns 429
    reset_rate_limiter()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_REQUESTS", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60)

    for _ in range(3):
        ok = await client.get("/api/v1/resumes")
        assert ok.status_code == 200

    limited = await client.get("/api/v1/resumes")
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers
