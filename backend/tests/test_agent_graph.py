"""Unit and graph-level tests for Part 3 LangGraph lead processing with mocked MCP tools."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.tools import tool
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import llm as llm_module
from app.agent.build_graph import build_graph, build_lead_subgraph
from app.agent.mcp_client import set_tools_cache
from app.agent.resumes import load_user_resumes
from app.agent.state import AgentState, Lead, LeadInput, LeadStatus, ResumeInfo
from app.core.config import settings
from app.models.resume import Resume


class _DummyStructuredRunnable:
    def __init__(self, schema: type[BaseModel]) -> None:
        self.schema = schema

    async def ainvoke(self, prompt: Any) -> BaseModel:
        name = self.schema.__name__
        if name == "PersonalizeOutput":
            return self.schema(hooks=[])
        if name == "EmailDraft":
            return self.schema(
                subject="Backend Engineer Role",
                body=(
                    "Hi there, I am reaching out regarding the Senior Backend Engineer role. "
                    "I have built distributed Python APIs at scale. My resume is attached. "
                    "Would you be open to a quick chat? Best, Outreach Sender"
                ),
            )
        if name == "CritiqueOutput":
            return self.schema(passed=True, issues=[])
        raise AssertionError(f"Unexpected schema {name}")


class _DummyLLM:
    def with_structured_output(self, schema: type[BaseModel]) -> _DummyStructuredRunnable:
        return _DummyStructuredRunnable(schema)


def _sample_resume() -> ResumeInfo:
    return ResumeInfo(
        id=uuid4(),
        label="Backend",
        candidate_name="Sam Patel",
        summary="Backend engineer building Python and PostgreSQL services.",
        skills=["Python", "FastAPI", "PostgreSQL"],
        domains=["backend"],
        is_default=True,
        text="Sam Patel - Built distributed Python APIs at scale using FastAPI and PostgreSQL.",
    )


def _make_mock_tools(
    find_email_fn: Callable[..., dict[str, Any]],
    get_profile_fn: Callable[..., dict[str, Any]] | None = None,
) -> list[Any]:
    @tool
    async def find_email(
        linkedin_url: str,
        first_name: str | None = None,
        last_name: str | None = None,
        company_domain: str | None = None,
    ) -> dict[str, Any]:
        """Mock find_email tool."""
        return find_email_fn(
            linkedin_url=linkedin_url,
            first_name=first_name,
            last_name=last_name,
            company_domain=company_domain,
        )

    @tool
    async def get_profile(linkedin_url: str) -> dict[str, Any]:
        """Mock get_profile tool."""
        if get_profile_fn is None:
            return {"found": False, "source": "manual", "reason": "disabled"}
        return get_profile_fn(linkedin_url=linkedin_url)

    return [find_email, get_profile]


def _initial_state(lead_inputs: list[LeadInput]) -> AgentState:
    return {
        "run_id": "test-run",
        "role": "Senior Backend Engineer",
        "job_description": None,
        "tone": "professional",
        "resume_mode": "auto",
        "pinned_resume_id": None,
        "resumes": [_sample_resume()],
        "lead_inputs": lead_inputs,
        "leads": {},
    }


@pytest.fixture(autouse=True)
def _reset_mcp_and_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    set_tools_cache(None)
    monkeypatch.setattr(llm_module, "get_llm", lambda **kwargs: _DummyLLM())


async def test_user_supplied_email_skips_find_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    called = False

    def fake_find_email(**kwargs: Any) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    set_tools_cache(_make_mock_tools(fake_find_email))
    graph = build_graph()
    result = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(
                    url="https://www.linkedin.com/in/jane-doe",
                    name="Jane Doe",
                    company="Acme",
                    email="Jane.Doe@Acme.com",
                )
            ]
        ),
        config={"configurable": {"thread_id": "t1"}},
    )
    assert called is False
    lead = next(iter(result["leads"].values()))
    assert lead.email_status == "user_provided"
    assert lead.email == "Jane.Doe@acme.com"
    assert lead.profile.company_domain == "acme.com"
    assert lead.status in {LeadStatus.DRAFTED, LeadStatus.NEEDS_ATTENTION}


async def test_verified_and_risky_gate_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")

    def fake_find_email(linkedin_url: str, **kwargs: Any) -> dict[str, Any]:
        if "risky" in linkedin_url:
            return {
                "email": "bob@risky.io",
                "status": "risky",
                "provider": "hunter",
                "person": {"full_name": "Bob Smith"},
            }
        return {
            "email": "alice@verified.io",
            "status": "verified",
            "provider": "hunter",
            "person": {"full_name": "Alice Jones"},
        }

    set_tools_cache(_make_mock_tools(fake_find_email))
    graph = build_graph()

    monkeypatch.setattr(settings, "ALLOW_RISKY_EMAILS", True)
    res_allowed = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(url="https://www.linkedin.com/in/alice"),
                LeadInput(url="https://www.linkedin.com/in/risky-bob"),
            ]
        ),
        config={"configurable": {"thread_id": "t2"}},
    )
    statuses_allowed = {lead.url: lead.status for lead in res_allowed["leads"].values()}
    assert statuses_allowed["https://www.linkedin.com/in/alice"] != LeadStatus.NEEDS_EMAIL
    assert statuses_allowed["https://www.linkedin.com/in/risky-bob"] != LeadStatus.NEEDS_EMAIL

    monkeypatch.setattr(settings, "ALLOW_RISKY_EMAILS", False)
    res_blocked = await graph.ainvoke(
        _initial_state([LeadInput(url="https://www.linkedin.com/in/risky-bob")]),
        config={"configurable": {"thread_id": "t3"}},
    )
    blocked_lead = next(iter(res_blocked["leads"].values()))
    assert blocked_lead.status == LeadStatus.NEEDS_EMAIL


async def test_manual_and_not_found_become_needs_email_with_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")

    def fake_find_email(linkedin_url: str, **kwargs: Any) -> dict[str, Any]:
        if "manual" in linkedin_url:
            return {
                "email": None,
                "status": "manual",
                "provider": "manual",
                "manual_lookup_url": "https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=x",
            }
        return {
            "email": None,
            "status": "not_found",
            "provider": "hunter",
            "manual_lookup_url": None,
        }

    set_tools_cache(_make_mock_tools(fake_find_email))
    graph = build_graph()
    res = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(url="https://www.linkedin.com/in/manual-lead"),
                LeadInput(url="https://www.linkedin.com/in/missing-lead"),
            ]
        ),
        config={"configurable": {"thread_id": "t4"}},
    )
    by_url = {lead.url: lead for lead in res["leads"].values()}
    manual_lead = by_url["https://www.linkedin.com/in/manual-lead"]
    assert manual_lead.status == LeadStatus.NEEDS_EMAIL
    assert manual_lead.manual_lookup_url is not None
    assert "mailmeteor.com" in manual_lead.manual_lookup_url
    assert by_url["https://www.linkedin.com/in/missing-lead"].status == LeadStatus.NEEDS_EMAIL


async def test_profile_merge_priority_and_free_mail_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "mock")

    def fake_find_email(**kwargs: Any) -> dict[str, Any]:
        return {
            "email": "jane@gmail.com",
            "status": "verified",
            "provider": "hunter",
            "person": {
                "full_name": "Person Name",
                "title": "Person Title",
                "company": "Person Company",
                "location": "New York, NY",
            },
        }

    def fake_get_profile(**kwargs: Any) -> dict[str, Any]:
        return {
            "found": True,
            "name": "MCP Name",
            "title": "MCP Title",
            "company": "MCP Company",
            "company_domain": "mcpdomain.io",
            "location": "Seattle, WA",
            "about": "Distributed systems leader.",
        }

    set_tools_cache(_make_mock_tools(fake_find_email, fake_get_profile))
    graph = build_graph()
    res = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(
                    url="https://www.linkedin.com/in/jane-doe",
                    name="User Name",
                    title=None,
                    company="User Company",
                    notes="Met at PyCon 2025",
                )
            ]
        ),
        config={"configurable": {"thread_id": "t5"}},
    )
    lead = next(iter(res["leads"].values()))
    assert lead.profile.name == "User Name"
    assert lead.profile.first_name == "User"
    assert lead.profile.title == "Person Title"
    assert lead.profile.company == "User Company"
    assert lead.profile.company_domain == "mcpdomain.io"
    assert lead.profile.location == "New York, NY"
    assert lead.profile.about == "Distributed systems leader."
    assert "Met at PyCon 2025" in lead.profile.allowed_text

    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    res_free = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(
                    url="https://www.linkedin.com/in/free-mail",
                    email="dev@gmail.com",
                    name="Dev",
                )
            ]
        ),
        config={"configurable": {"thread_id": "t5b"}},
    )
    free_lead = next(iter(res_free["leads"].values()))
    assert free_lead.profile.company_domain is None


async def test_missing_name_becomes_needs_details(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")

    def fake_find_email(**kwargs: Any) -> dict[str, Any]:
        return {
            "email": "anon@acme.com",
            "status": "verified",
            "provider": "hunter",
            "person": None,
        }

    set_tools_cache(_make_mock_tools(fake_find_email))
    graph = build_graph()
    res = await graph.ainvoke(
        _initial_state([LeadInput(url="https://www.linkedin.com/in/anon")]),
        config={"configurable": {"thread_id": "t6"}},
    )
    lead = next(iter(res["leads"].values()))
    assert lead.status == LeadStatus.NEEDS_DETAILS
    assert lead.skip_reason


async def test_dedupe_invalid_url_and_cap_25_to_20(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")

    def fake_find_email(**kwargs: Any) -> dict[str, Any]:
        return {
            "email": "x@acme.com",
            "status": "verified",
            "provider": "mock",
            "person": {"full_name": "Test User"},
        }

    set_tools_cache(_make_mock_tools(fake_find_email))
    graph = build_graph()

    res_dup = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(url="linkedin.com/in/Jane-Doe/?trk=1", name="Jane Doe"),
                LeadInput(
                    url="https://www.linkedin.com/in/jane-doe/",
                    company="Acme",
                    name="Other",
                ),
                LeadInput(url="https://example.com/not-linkedin"),
            ]
        ),
        config={"configurable": {"thread_id": "t7"}},
    )
    assert len(res_dup["leads"]) == 2
    by_url = {lead.url: lead for lead in res_dup["leads"].values()}
    merged = by_url["https://www.linkedin.com/in/jane-doe"]
    assert merged.profile.name == "Jane Doe"
    assert merged.profile.company == "Acme"
    invalid = by_url["https://example.com/not-linkedin"]
    assert invalid.status == LeadStatus.INVALID_URL
    assert invalid.skip_reason

    many = [LeadInput(url=f"https://www.linkedin.com/in/user-{i}") for i in range(25)]
    res_cap = await graph.ainvoke(
        _initial_state(many),
        config={"configurable": {"thread_id": "t8"}},
    )
    assert len(res_cap["leads"]) == 20


async def test_one_lead_exception_does_not_stop_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")

    def flaky_find_email(linkedin_url: str, **kwargs: Any) -> dict[str, Any]:
        if "boom" in linkedin_url:
            raise RuntimeError("upstream crash")
        return {
            "email": "ok@acme.com",
            "status": "verified",
            "provider": "mock",
            "person": {"full_name": "Good Lead"},
        }

    from app.agent.nodes import resolve_email as resolve_mod

    async def fast_retry(fn, max_retries=2, backoff_seconds=0.0, **kwargs):  # type: ignore[no-untyped-def]
        for attempt in range(max_retries + 1):
            try:
                return await fn()
            except Exception:
                if attempt == max_retries:
                    raise

    monkeypatch.setattr(resolve_mod, "call_with_retries", fast_retry)
    set_tools_cache(_make_mock_tools(flaky_find_email))

    graph = build_graph()
    res = await graph.ainvoke(
        _initial_state(
            [
                LeadInput(url="https://www.linkedin.com/in/boom-lead"),
                LeadInput(url="https://www.linkedin.com/in/good-lead"),
            ]
        ),
        config={"configurable": {"thread_id": "t9"}},
    )
    by_url = {lead.url: lead for lead in res["leads"].values()}
    assert by_url["https://www.linkedin.com/in/boom-lead"].status == LeadStatus.FAILED
    assert by_url["https://www.linkedin.com/in/boom-lead"].error
    assert by_url["https://www.linkedin.com/in/good-lead"].status in {
        LeadStatus.DRAFTED,
        LeadStatus.NEEDS_ATTENTION,
    }


async def test_build_lead_subgraph_build_profile_entry_and_load_resumes(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PROFILE_PROVIDER", "manual")
    user_id = settings.DEV_USER_ID
    db_session.add(
        Resume(
            id=uuid4(),
            user_id=user_id,
            label="Backend",
            filename="backend.pdf",
            file_path="u/backend.pdf",
            mime_type="application/pdf",
            raw_text="Python FastAPI PostgreSQL backend engineer resume text " * 5,
            is_default=True,
        )
    )
    await db_session.commit()

    resumes = await load_user_resumes(db_session, user_id)
    assert len(resumes) == 1
    assert resumes[0].label == "Backend"

    sub = build_lead_subgraph(entry="build_profile")
    lead = Lead(
        lead_id="l1",
        input=LeadInput(url="https://www.linkedin.com/in/rerun", name="Rerun User"),
        url="https://www.linkedin.com/in/rerun",
        email="rerun@company.io",
        email_status="user_provided",
        status=LeadStatus.PENDING,
    )
    out = await sub.ainvoke({"lead": lead, "resumes": resumes, "role": "Backend Engineer"})
    assert out["lead"].profile.company_domain == "company.io"
    assert out["lead"].status in {LeadStatus.DRAFTED, LeadStatus.NEEDS_ATTENTION}
