"""Tests for Part 4 LLM nodes, resume analysis endpoint, prompts, and critique loop."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent import llm as llm_module
from app.agent.build_graph import build_graph, build_lead_subgraph
from app.agent.mcp_client import set_tools_cache
from app.agent.nodes.critique import CritiqueOutput
from app.agent.nodes.personalize import PersonalizeOutput, personalize
from app.agent.nodes.select_resume import SelectResumeOutput, select_resume
from app.agent.state import (
    AgentState,
    EmailDraft,
    HookItem,
    Lead,
    LeadInput,
    LeadProfile,
    LeadStatus,
    ResumeInfo,
)
from app.core.config import settings
from app.services.resume_analysis import ResumeAnalysisResult


class RecordingFakeLLM:
    """Fake chat model supporting with_structured_output and recording all invocations."""

    def __init__(self, handler: Callable[[str, str, float], BaseModel]) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, float]] = []
        self._temperature = 0.0

    def bind_config(self, temperature: float) -> "RecordingFakeLLM":
        self._temperature = temperature
        return self

    def with_structured_output(self, schema: type[BaseModel]) -> Any:
        parent = self

        class _Runnable:
            async def ainvoke(self, prompt: Any) -> BaseModel:
                schema_name = schema.__name__
                prompt_text = str(prompt)
                parent.calls.append((schema_name, prompt_text, parent._temperature))
                return parent.handler(schema_name, prompt_text, parent._temperature)

        return _Runnable()


def _install_fake_llm(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[str, str, float], BaseModel],
) -> RecordingFakeLLM:
    fake = RecordingFakeLLM(handler)

    def _get_llm(temperature: float = 0.0, max_tokens: int | None = None) -> RecordingFakeLLM:
        assert max_tokens is not None and max_tokens > 0
        return fake.bind_config(temperature)

    monkeypatch.setattr(llm_module, "get_llm", _get_llm)
    return fake


def _two_resumes() -> tuple[ResumeInfo, ResumeInfo]:
    default_r = ResumeInfo(
        id=uuid4(),
        label="Backend",
        candidate_name="Sam Patel",
        summary="Backend engineer",
        skills=["Python", "FastAPI"],
        domains=["backend"],
        is_default=True,
        text="Sam Patel built Python FastAPI microservices and PostgreSQL pipelines.",
    )
    ml_r = ResumeInfo(
        id=uuid4(),
        label="ML Systems",
        candidate_name="Sam Patel",
        summary="ML systems engineer",
        skills=["PyTorch", "LangGraph"],
        domains=["ai"],
        is_default=False,
        text="Sam Patel built RAG retrieval pipelines and PyTorch inference services.",
    )
    return default_r, ml_r


async def test_resume_analyze_endpoint_and_upload_failure_tolerance(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1) Upload with failing LLM -> upload STILL succeeds (201) and leaves summary/skills empty
    def failing_handler(schema_name: str, prompt: str, temp: float) -> BaseModel:
        raise RuntimeError("LLM down")

    _install_fake_llm(monkeypatch, failing_handler)

    from tests.test_resumes import SAMPLE_RESUME_TEXT, make_pdf_bytes

    upload_resp = await client.post(
        "/api/v1/resumes",
        data={"label": "Backend"},
        files={"file": ("backend.pdf", make_pdf_bytes(SAMPLE_RESUME_TEXT), "application/pdf")},
    )
    assert upload_resp.status_code == 201
    resume_id = upload_resp.json()["id"]
    assert upload_resp.json()["summary"] is None

    # 2) Explicit POST /resumes/{id}/analyze populates candidate_name, summary, skills, domains
    def ok_handler(schema_name: str, prompt: str, temp: float) -> BaseModel:
        assert schema_name == "ResumeAnalysisResult"
        assert temp == 0.0
        return ResumeAnalysisResult(
            candidate_name="Jane Doe",
            summary="Senior backend engineer with 7 years in Python, FastAPI, and PostgreSQL.",
            skills=["Python", "FastAPI", "PostgreSQL"],
            domains=["distributed systems", "cloud"],
            seniority="senior",
        )

    _install_fake_llm(monkeypatch, ok_handler)
    analyze_resp = await client.post(f"/api/v1/resumes/{resume_id}/analyze")
    assert analyze_resp.status_code == 200
    body = analyze_resp.json()
    assert body["candidate_name"] == "Jane Doe"
    assert "Senior backend engineer" in body["summary"]
    assert body["skills"] == ["Python", "FastAPI", "PostgreSQL"]
    assert body["domains"] == ["distributed systems", "cloud"]


async def test_select_resume_pinned_and_single_skip_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r1, r2 = _two_resumes()
    fake = _install_fake_llm(
        monkeypatch,
        lambda *_: pytest.fail("LLM should not be called"),
    )

    lead = Lead(
        lead_id="l1",
        input=LeadInput(url="https://www.linkedin.com/in/jane"),
        url="https://www.linkedin.com/in/jane",
        profile=LeadProfile(name="Jane", first_name="Jane", title="CTO", company="Acme"),
        status=LeadStatus.PROFILE_READY,
    )

    # Pinned skips LLM
    pinned_out = await select_resume(
        {
            "lead": lead,
            "role": "ML Engineer",
            "resume_mode": "pinned",
            "pinned_resume_id": str(r2.id),
            "resumes": [r1, r2],
        }
    )
    assert pinned_out["lead"].selected_resume_id == str(r2.id)
    assert fake.calls == []

    # Single resume skips LLM
    single_out = await select_resume(
        {
            "lead": lead,
            "role": "ML Engineer",
            "resume_mode": "auto",
            "resumes": [r1],
        }
    )
    assert single_out["lead"].selected_resume_id == str(r1.id)
    assert fake.calls == []


async def test_select_resume_invalid_id_and_low_confidence_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r1, r2 = _two_resumes()
    lead = Lead(
        lead_id="l1",
        input=LeadInput(url="https://www.linkedin.com/in/jane"),
        url="https://www.linkedin.com/in/jane",
        profile=LeadProfile(name="Jane", first_name="Jane", title="VP", company="Acme"),
        status=LeadStatus.PROFILE_READY,
    )

    # Invalid resume_id -> fallback to default r1
    _install_fake_llm(
        monkeypatch,
        lambda *_: SelectResumeOutput(
            resume_id="nonexistent-id",
            reason="Picked unknown",
            confidence=0.9,
        ),
    )
    out_invalid = await select_resume(
        {"lead": lead, "role": "Backend", "resume_mode": "auto", "resumes": [r1, r2]}
    )
    assert out_invalid["lead"].selected_resume_id == str(r1.id)
    assert "fallback to default" in (out_invalid["lead"].resume_reason or "").lower()

    # Low confidence -> fallback to default r1
    _install_fake_llm(
        monkeypatch,
        lambda *_: SelectResumeOutput(
            resume_id=str(r2.id),
            reason="Uncertain fit",
            confidence=0.3,
        ),
    )
    out_low = await select_resume(
        {"lead": lead, "role": "Backend", "resume_mode": "auto", "resumes": [r1, r2]}
    )
    assert out_low["lead"].selected_resume_id == str(r1.id)
    assert "fallback to default" in (out_low["lead"].resume_reason or "").lower()


async def test_personalize_drops_fake_evidence_and_skips_thin_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    allowed = (
        "Name: Jane Doe\n"
        "Title: VP of Engineering\n"
        "Company: Acme Cloud\n"
        "Notes: Hiring staff backend engineers for our distributed Kafka and Python data plane. "
        "Recently published a post about migrating 40 microservices to async Python on Kubernetes."
    )
    assert len(allowed) >= settings.PERSONALIZE_MIN_CHARS

    _install_fake_llm(
        monkeypatch,
        lambda *_: PersonalizeOutput(
            hooks=[
                HookItem(
                    hook="Your migration to async Python on Kubernetes",
                    evidence="migrating 40 microservices to async Python on Kubernetes",
                ),
                HookItem(
                    hook="Fake Stanford robotics talk",
                    evidence="This sentence does not exist anywhere in allowed_text",
                ),
            ]
        ),
    )
    rich_lead = Lead(
        lead_id="l_rich",
        input=LeadInput(url="https://www.linkedin.com/in/jane"),
        url="https://www.linkedin.com/in/jane",
        profile=LeadProfile(name="Jane Doe", first_name="Jane", allowed_text=allowed),
        status=LeadStatus.PROFILE_READY,
    )
    out_rich = await personalize({"lead": rich_lead, "role": "Backend Engineer"})
    assert len(out_rich["lead"].hooks) == 1
    assert "async Python" in out_rich["lead"].hooks[0].hook

    # Thin profile (< PERSONALIZE_MIN_CHARS=200) skips LLM & produces 0 hooks + generic draft
    r1, _ = _two_resumes()
    thin_allowed = "Name: Alex Kim\nTitle: Engineering Manager\nCompany: Beta"
    assert len(thin_allowed) < settings.PERSONALIZE_MIN_CHARS

    def thin_handler(schema_name: str, prompt: str, temp: float) -> BaseModel:
        if schema_name == "PersonalizeOutput":
            raise AssertionError("personalize LLM must be skipped on thin profile")
        if schema_name == "EmailDraft":
            assert temp == pytest.approx(settings.LLM_DRAFT_TEMPERATURE)
            assert "NO personal claims" in prompt
            return EmailDraft(
                subject="Backend Engineer Interest",
                body=(
                    "Hi Alex, I am reaching out regarding the Backend Engineer opening at Beta. "
                    "I have built distributed Python and FastAPI services at scale. "
                    "My resume is attached — would you be open to a brief chat? Best, Sam Patel"
                ),
            )
        if schema_name == "CritiqueOutput":
            return CritiqueOutput(passed=True, issues=[])
        raise AssertionError(schema_name)

    fake = _install_fake_llm(monkeypatch, thin_handler)
    thin_lead = Lead(
        lead_id="l_thin",
        input=LeadInput(url="https://www.linkedin.com/in/alex"),
        url="https://www.linkedin.com/in/alex",
        profile=LeadProfile(
            name="Alex Kim",
            first_name="Alex",
            title="Engineering Manager",
            company="Beta",
            allowed_text=thin_allowed,
        ),
        status=LeadStatus.PROFILE_READY,
    )
    sub = build_lead_subgraph(entry="select_resume")
    final = await sub.ainvoke(
        {
            "lead": thin_lead,
            "role": "Backend Engineer",
            "tone": "professional",
            "resume_mode": "auto",
            "resumes": [r1],
        }
    )
    updated = final["lead"]
    assert updated.hooks == []
    assert updated.status == LeadStatus.DRAFTED
    assert updated.draft is not None
    assert not any(call[0] == "PersonalizeOutput" for call in fake.calls)


async def test_critique_loop_stops_at_2_revisions_and_sets_needs_attention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r1, _ = _two_resumes()

    def bad_draft_handler(schema_name: str, prompt: str, temp: float) -> BaseModel:
        if schema_name == "EmailDraft":
            return EmailDraft(
                subject="Quick question",
                body="Hello [FIRST_NAME], guaranteed 10x results without mentioning the file.",
            )
        if schema_name == "CritiqueOutput":
            return CritiqueOutput(passed=False, issues=["Unverified claim."])
        raise AssertionError(schema_name)

    _install_fake_llm(monkeypatch, bad_draft_handler)
    lead = Lead(
        lead_id="l_bad",
        input=LeadInput(url="https://www.linkedin.com/in/jane"),
        url="https://www.linkedin.com/in/jane",
        profile=LeadProfile(name="Jane Doe", first_name="Jane", allowed_text="Name: Jane Doe"),
        selected_resume_id=str(r1.id),
        status=LeadStatus.PROFILE_READY,
    )
    sub = build_lead_subgraph(entry="draft_email")
    out = await sub.ainvoke(
        {
            "lead": lead,
            "role": "Backend Engineer",
            "tone": "professional",
            "resumes": [r1],
        }
    )
    updated = out["lead"]
    assert updated.revision_count == 2
    assert updated.status == LeadStatus.NEEDS_ATTENTION
    assert updated.critique_issues


async def test_needs_email_leads_never_call_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    set_tools_cache(None)

    @tool
    async def find_email(linkedin_url: str, **kwargs: Any) -> dict[str, Any]:
        """Mock find_email returning manual fallback."""
        return {
            "email": None,
            "status": "manual",
            "provider": "manual",
            "manual_lookup_url": "https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=x",
        }

    @tool
    async def get_profile(linkedin_url: str) -> dict[str, Any]:
        """Mock get_profile."""
        return {"found": False}

    set_tools_cache([find_email, get_profile])
    fake = _install_fake_llm(
        monkeypatch,
        lambda *_: pytest.fail("LLM must never be called for needs_email leads"),
    )

    r1, r2 = _two_resumes()
    graph = build_graph()
    state: AgentState = {
        "run_id": "no-llm",
        "role": "Backend Engineer",
        "job_description": None,
        "tone": "professional",
        "resume_mode": "auto",
        "pinned_resume_id": None,
        "resumes": [r1, r2],
        "lead_inputs": [
            LeadInput(url="https://www.linkedin.com/in/manual-only"),
            LeadInput(url="https://example.com/bad-url"),
        ],
        "leads": {},
    }
    res = await graph.ainvoke(state, config={"configurable": {"thread_id": "no-llm"}})
    assert fake.calls == []
    statuses = {lead.status for lead in res["leads"].values()}
    assert statuses == {LeadStatus.NEEDS_EMAIL, LeadStatus.INVALID_URL}


async def test_draft_email_entry_rerun_works(monkeypatch: pytest.MonkeyPatch) -> None:
    r1, _ = _two_resumes()

    def ok_draft_handler(schema_name: str, prompt: str, temp: float) -> BaseModel:
        if schema_name == "EmailDraft":
            return EmailDraft(
                subject="Backend Engineer Role at Acme",
                body=(
                    "Hi Jane, I saw the Backend Engineer opening at Acme. "
                    "I have built FastAPI and PostgreSQL systems at scale. "
                    "My resume is attached — would you have 10 minutes this week? Best, Sam Patel"
                ),
            )
        if schema_name == "CritiqueOutput":
            return CritiqueOutput(passed=True, issues=[])
        raise AssertionError(schema_name)

    fake = _install_fake_llm(monkeypatch, ok_draft_handler)
    lead = Lead(
        lead_id="l_rerun",
        input=LeadInput(url="https://www.linkedin.com/in/jane"),
        url="https://www.linkedin.com/in/jane",
        profile=LeadProfile(
            name="Jane Doe",
            first_name="Jane",
            title="CTO",
            company="Acme",
            allowed_text="Name: Jane Doe\nTitle: CTO\nCompany: Acme",
        ),
        selected_resume_id=str(r1.id),
        status=LeadStatus.PROFILE_READY,
    )
    sub = build_lead_subgraph(entry="draft_email")
    res = await sub.ainvoke(
        {"lead": lead, "role": "Backend Engineer", "tone": "professional", "resumes": [r1]}
    )
    updated = res["lead"]
    assert updated.status == LeadStatus.DRAFTED
    assert [c[0] for c in fake.calls] == ["EmailDraft", "CritiqueOutput"]
