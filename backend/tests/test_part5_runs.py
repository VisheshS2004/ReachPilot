"""API, SSE, human review, regenerate, late lead, and send tests for Part 5."""

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent import llm as llm_module
from app.agent.mcp_client import set_tools_cache
from app.agent.nodes.critique import CritiqueOutput
from app.agent.nodes.personalize import PersonalizeOutput
from app.agent.nodes.select_resume import SelectResumeOutput
from app.agent.state import EmailDraft
from app.core.config import settings
from app.services.resume_analysis import ResumeAnalysisResult


class _Part5FakeLLM:
    def __init__(self, handler: Any) -> None:
        self.handler = handler
        self._temperature = 0.0

    def with_structured_output(self, schema: type[BaseModel]) -> Any:
        parent = self

        class _Runnable:
            async def ainvoke(self, prompt: Any) -> BaseModel:
                return parent.handler(schema.__name__, str(prompt))

        return _Runnable()


def _install_fake_llm(monkeypatch: pytest.MonkeyPatch, handler: Any | None = None) -> None:
    def default_handler(schema_name: str, prompt: str) -> BaseModel:
        if schema_name == "ResumeAnalysisResult":
            return ResumeAnalysisResult(
                candidate_name="Sam Patel",
                summary="Senior backend engineer with Python and FastAPI experience.",
                skills=["Python", "FastAPI"],
                domains=["backend"],
                seniority="senior",
            )
        if schema_name == "SelectResumeOutput":
            # Pick first resume ID mentioned in prompt unless overridden
            for line in prompt.splitlines():
                if "resume_id:" in line:
                    rid = line.split("resume_id:", 1)[1].strip()
                    return SelectResumeOutput(resume_id=rid, reason="Good match", confidence=0.9)
            raise AssertionError("No resume_id in prompt")
        if schema_name == "PersonalizeOutput":
            return PersonalizeOutput(hooks=[])
        if schema_name == "EmailDraft":
            first_name = "there"
            for line in prompt.splitlines():
                if line.startswith("- First Name:"):
                    first_name = line.split(":", 1)[1].strip()
                    break
            return EmailDraft(
                subject="Backend Engineer Role",
                body=(
                    f"Hi {first_name}, I am reaching out about the Backend Engineer role. "
                    "I have built distributed Python APIs at scale. My resume is attached. "
                    "Would you be open to a quick chat? Best, Sam Patel"
                ),
            )
        if schema_name == "CritiqueOutput":
            return CritiqueOutput(passed=True, issues=[])
        raise AssertionError(schema_name)

    fn = handler or default_handler
    monkeypatch.setattr(llm_module, "get_llm", lambda **kwargs: _Part5FakeLLM(fn))


def _install_mock_mcp_tools(outbox_dir: Path, allow_send_fn: Any) -> list[Any]:
    @tool
    async def find_email(
        linkedin_url: str,
        first_name: str | None = None,
        last_name: str | None = None,
        company_domain: str | None = None,
    ) -> dict[str, Any]:
        """Mock find_email tool."""
        if "notfound" in linkedin_url:
            return {
                "email": None,
                "status": "not_found",
                "provider": "mock",
                "manual_lookup_url": "https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=x",
            }
        if "risky" in linkedin_url:
            return {
                "email": "bob@risky.io",
                "status": "risky",
                "provider": "mock",
                "person": {"full_name": "Bob Risky", "company": "RiskyCo"},
            }
        return {
            "email": "jane@acme.io",
            "status": "verified",
            "provider": "mock",
            "person": {"full_name": "Jane Doe", "company": "Acme"},
        }

    @tool
    async def get_profile(linkedin_url: str) -> dict[str, Any]:
        """Mock get_profile."""
        return {"found": False, "source": "manual", "reason": "disabled"}

    @tool
    async def create_draft(
        to: str,
        subject: str,
        body: str,
        attachment_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        """Mock create_draft writing an .eml file."""
        outbox_dir.mkdir(parents=True, exist_ok=True)
        draft_id = f"draft_{abs(hash((to, subject))) % 100000}"
        eml = outbox_dir / f"{draft_id}.eml"
        eml.write_text(
            f"To: {to}\nSubject: {subject}\nAttachments: {attachment_paths}\n\n{body}",
            encoding="utf-8",
        )
        return {"draft_id": draft_id, "status": "draft", "file_path": str(eml)}

    @tool
    async def send_draft(draft_id: str) -> dict[str, Any]:
        """Mock send_draft guarded by ALLOW_SEND."""
        if not allow_send_fn():
            raise ValueError("ALLOW_SEND=false")
        return {"draft_id": draft_id, "status": "sent", "provider": "mock"}

    @tool
    async def get_credit_usage() -> list[dict[str, Any]]:
        """Mock get_credit_usage."""
        return [
            {"provider": "mock", "month": "2026-12", "used": 1, "limit": None, "remaining": None}
        ]

    tools = [find_email, get_profile, create_draft, send_draft, get_credit_usage]
    set_tools_cache(tools)
    return tools


async def _upload_resume(client: AsyncClient, label: str) -> str:
    from tests.test_resumes import SAMPLE_RESUME_TEXT, make_pdf_bytes

    resp = await client.post(
        "/api/v1/resumes",
        data={"label": label},
        files={"file": (f"{label}.pdf", make_pdf_bytes(SAMPLE_RESUME_TEXT), "application/pdf")},
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


async def _wait_for_run_status(
    client: AsyncClient,
    run_id: str,
    target_statuses: set[str],
) -> dict[str, Any]:
    for _ in range(100):
        detail = (await client.get(f"/api/v1/runs/{run_id}")).json()
        if detail["status"] in target_statuses:
            return detail
        await asyncio.sleep(0.05)
    raise AssertionError(f"Run {run_id} did not reach {target_statuses}")


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    current_event = "message"
    for line in raw_text.splitlines():
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            payload = json.loads(line.split(":", 1)[1].strip())
            events.append((current_event, payload))
    return events


async def test_full_run_review_regenerate_sse_and_late_lead(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    monkeypatch.setattr(settings, "ALLOW_SEND", False)
    _install_fake_llm(monkeypatch)
    outbox_dir = tmp_path / "outbox"
    _install_mock_mcp_tools(outbox_dir, lambda: settings.ALLOW_SEND)

    resume1_id = await _upload_resume(client, "Backend")
    resume2_id = await _upload_resume(client, "Platform")

    # 1) Create run with 1 verified lead + 1 notfound lead
    create_resp = await client.post(
        "/api/v1/runs",
        json={
            "role": "Senior Backend Engineer",
            "tone": "professional",
            "resume_mode": "auto",
            "send_mode": "draft",
            "leads": [
                {"url": "https://www.linkedin.com/in/jane-doe", "name": "Jane Doe"},
                {"url": "https://www.linkedin.com/in/notfound-alex", "name": "Alex Missing"},
            ],
        },
    )
    assert create_resp.status_code == 202
    run_id = create_resp.json()["run_id"]

    # Wait for awaiting_review
    detail = await _wait_for_run_status(client, run_id, {"awaiting_review"})
    by_url = {lead["url"]: lead for lead in detail["leads"]}
    jane = by_url["https://www.linkedin.com/in/jane-doe"]
    alex = by_url["https://www.linkedin.com/in/notfound-alex"]
    assert jane["status"] == "drafted"
    assert alex["status"] == "needs_email"

    # 2) Regenerate without resume_id (entry=select_resume) and with resume_id (entry=draft_email)
    regen1 = await client.post(
        f"/api/v1/runs/{run_id}/leads/{jane['id']}/regenerate",
        json={"instruction": "Keep it extra concise."},
    )
    assert regen1.status_code == 200
    assert regen1.json()["status"] == "drafted"

    regen2 = await client.post(
        f"/api/v1/runs/{run_id}/leads/{jane['id']}/regenerate",
        json={"resume_id": resume2_id, "instruction": "Emphasize platform work."},
    )
    assert regen2.status_code == 200
    assert regen2.json()["selected_resume_id"] == resume2_id

    # 3) Late approve refused with 409 while run is still awaiting_review
    early_approve = await client.post(
        f"/api/v1/runs/{run_id}/leads/{alex['id']}/approve",
        json={},
    )
    assert early_approve.status_code == 409

    # 4) Submit human review with resume override + edited subject/body
    review_resp = await client.post(
        f"/api/v1/runs/{run_id}/review",
        json={
            "decisions": [
                {
                    "lead_id": jane["id"],
                    "action": "approve",
                    "resume_id": resume1_id,
                    "subject": "Edited Subject",
                    "body": "Hi Jane, edited body missing the file note.",
                }
            ]
        },
    )
    assert review_resp.status_code == 200
    completed = review_resp.json()
    assert completed["status"] == "completed"
    jane_done = next(lead for lead in completed["leads"] if lead["id"] == jane["id"])
    assert jane_done["status"] == "draft_created"
    assert jane_done["selected_resume_id"] == resume1_id
    assert jane_done["mail_draft_id"]
    assert any("attach" in w.lower() for w in jane_done["critique_notes"])
    assert len(list(outbox_dir.glob("*.eml"))) == 1

    # 5) Check SSE endpoint emits snapshot + buffered events + run_completed in order
    sse_resp = await client.get(f"/api/v1/runs/{run_id}/events")
    assert sse_resp.status_code == 200
    parsed_events = _parse_sse_events(sse_resp.text)
    event_names = [name for name, _ in parsed_events]
    assert event_names[0] == "snapshot"
    assert event_names[-1] == "run_completed"

    # Also verify raw broker history contains full lifecycle order
    from app.services.run_runner import event_broker

    history_names = [name for name, _ in event_broker._history[run_id]]
    assert history_names[0] == "run_started"
    assert "lead_update" in history_names
    assert "awaiting_review" in history_names
    assert history_names[-1] == "run_completed"
    assert history_names.index("run_started") < history_names.index("awaiting_review")
    assert history_names.index("awaiting_review") < history_names.index("run_completed")

    # 6) Late lead flow: needs_email -> add email -> draft -> approve -> draft_created
    late_email = await client.post(
        f"/api/v1/runs/{run_id}/leads/{alex['id']}/email",
        json={"email": "alex@example.io", "company": "ExampleCo"},
    )
    assert late_email.status_code == 200
    assert late_email.json()["status"] == "drafted"
    assert late_email.json()["email_source"] == "user"

    late_approve = await client.post(
        f"/api/v1/runs/{run_id}/leads/{alex['id']}/approve",
        json={},
    )
    assert late_approve.status_code == 200
    assert late_approve.json()["status"] == "draft_created"
    assert len(list(outbox_dir.glob("*.eml"))) == 2

    # 7) List runs & get run
    runs_list = (await client.get("/api/v1/runs")).json()
    assert len(runs_list) == 1
    assert UUID(runs_list[0]["id"]) == UUID(run_id)


async def test_sse_live_order_and_risky_approval_refused_without_ack(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    monkeypatch.setattr(settings, "ALLOW_SEND", False)
    monkeypatch.setattr(settings, "ALLOW_RISKY_EMAILS", True)
    _install_fake_llm(monkeypatch)
    _install_mock_mcp_tools(tmp_path / "outbox", lambda: settings.ALLOW_SEND)
    await _upload_resume(client, "Backend")

    # Refuse send_mode="send" while ALLOW_SEND=false
    refused_send = await client.post(
        "/api/v1/runs",
        json={
            "role": "Backend",
            "urls": ["https://www.linkedin.com/in/jane-doe"],
            "send_mode": "send",
        },
    )
    assert refused_send.status_code == 400

    # Create run with a risky lead
    create_resp = await client.post(
        "/api/v1/runs",
        json={"role": "Backend", "urls": ["https://www.linkedin.com/in/risky-bob"]},
    )
    assert create_resp.status_code == 202
    run_id = create_resp.json()["run_id"]
    detail = await _wait_for_run_status(client, run_id, {"awaiting_review"})
    risky_lead = detail["leads"][0]
    assert risky_lead["email_status"] == "risky"

    # Review without acknowledge_risky=true -> 422
    bad_review = await client.post(
        f"/api/v1/runs/{run_id}/review",
        json={"decisions": [{"lead_id": risky_lead["id"], "action": "approve"}]},
    )
    assert bad_review.status_code == 422

    # Review with acknowledge_risky=true -> succeeds
    ok_review = await client.post(
        f"/api/v1/runs/{run_id}/review",
        json={
            "decisions": [
                {
                    "lead_id": risky_lead["id"],
                    "action": "approve",
                    "acknowledge_risky": True,
                }
            ]
        },
    )
    assert ok_review.status_code == 200
    assert ok_review.json()["status"] == "completed"
    assert ok_review.json()["leads"][0]["status"] == "draft_created"


async def test_run_with_no_reviewable_leads_completes_immediately(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    _install_fake_llm(monkeypatch)
    _install_mock_mcp_tools(tmp_path / "outbox", lambda: False)
    await _upload_resume(client, "Backend")

    create_resp = await client.post(
        "/api/v1/runs",
        json={"role": "Backend", "urls": ["https://www.linkedin.com/in/notfound-only"]},
    )
    assert create_resp.status_code == 202
    run_id = create_resp.json()["run_id"]
    done = await _wait_for_run_status(client, run_id, {"completed"})
    assert done["leads"][0]["status"] == "needs_email"


async def test_config_and_usage_endpoints(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_mock_mcp_tools(tmp_path / "outbox", lambda: False)

    cfg = await client.get("/api/v1/config")
    assert cfg.status_code == 200
    assert cfg.json() == {
        "allow_send": settings.ALLOW_SEND,
        "allow_risky_emails": settings.ALLOW_RISKY_EMAILS,
        "max_emails_per_day": settings.MAX_EMAILS_PER_DAY,
        "emails_used_today": 0,
        "emails_remaining_today": settings.MAX_EMAILS_PER_DAY,
        "contact_cooldown_days": settings.CONTACT_COOLDOWN_DAYS,
    }

    usage_ok = await client.get("/api/v1/usage")
    assert usage_ok.status_code == 200
    assert usage_ok.json()[0]["provider"] == "mock"

    # When MCP server is down, /usage returns []
    set_tools_cache([])
    usage_down = await client.get("/api/v1/usage")
    assert usage_down.status_code == 200
    assert usage_down.json() == []
