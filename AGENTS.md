# Outreach Agent

## What we're building
An agent that takes LinkedIn profile URLs for one or more people, a target job
role, and the user's saved resumes (2-3 or more). For each person it finds a
verified email, picks the most suitable resume, and drafts a personalized
outreach email. The user reviews and approves before anything is sent.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2.0 (async), Alembic, PostgreSQL, Pydantic v2
- Agent: LangGraph + LangChain; external tools via MCP (FastMCP servers, langchain-mcp-adapters)
- Frontend: Next.js (App Router, TypeScript, Tailwind)
- Tooling: uv for Python deps, pytest, ruff, Docker Compose for Postgres

## Repo layout
outreach-agent/
  AGENTS.md
  docker-compose.yml
  backend/   (app/, mcp_servers/, tests/, alembic/)
  frontend/

## Rules
- We build in numbered parts. Implement ONLY what the current prompt asks.
  Do not scaffold or stub future parts.
- Never hardcode secrets. Read config from env via pydantic-settings and keep .env.example updated.
- Never scrape LinkedIn directly. Profile data comes only through the Profile MCP server.
- Never send an email automatically. Default is to create a draft; sending needs explicit user approval.
- Use type hints everywhere, async IO, small modules, and ruff for lint/format.
- Ask before adding a dependency that the prompt does not list.
- Every part ends with: passing tests, README section updated, and a short
  summary of exactly what to run to verify it.
  ## Email and profile data source (supersedes earlier notes)
- Email lookup uses a provider chain from EMAIL_PROVIDERS, default "prospeo,hunter,manual".
  First provider that returns an email wins. "manual" makes no external call; it only builds a
  lookup link the user opens in their own browser: https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=<urlencoded>
- NEVER automate, scrape, or call mailmeteor.com pages or endpoints. We only build the link.
- Email statuses: verified, risky (catch-all/unknown), not_found, manual, user_provided.
- Each lead may carry user-entered fields: name, company, title, email, notes (text pasted from the profile).
  If the user supplies an email, the lookup is skipped (status user_provided).
- Lead profile = user fields > data returned by the email lookup (person) > optional profile provider.
  profile.allowed_text is the ONLY text later steps may cite when making claims about the recipient.
- Risky emails continue with a warning when ALLOW_RISKY_EMAILS=true (default true) and are never auto-approved.
- Free-tier credit limits are tracked per provider per month (PROSPEO_MONTHLY_LIMIT=100, HUNTER_MONTHLY_LIMIT=50).
  Lookups are cached so credits are never spent twice on the same person.
- Provider endpoints must be implemented from the provider's OFFICIAL docs. Never guess an endpoint or field name.