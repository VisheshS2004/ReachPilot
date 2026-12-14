<!-- Project documentation and setup guide for running, configuring, hardening, and deploying Outreach Agent. -->
# Outreach Agent

An agentic job-outreach assistant that takes LinkedIn profile URLs, a target job role, and your saved resumes, resolves verified emails via a configurable provider chain, selects the best-matching resume per recipient, drafts grounded outreach emails, and pauses for human review before creating Gmail drafts (or sending when explicitly enabled).

---

## Architecture

```mermaid
flowchart LR
  UI["Next.js Web UI (/resumes, /runs, /safety)"] -->|HTTP + SSE| API["FastAPI Backend (/api/v1)"]
  API -->|SQLAlchemy + Alembic| DB["PostgreSQL / Supabase"]
  API -->|LangGraph + Checkpointer| Graph["Outreach LangGraph Pipeline"]
  Graph -->|Structured Outputs| LLM["Configured LLM (OpenAI / Anthropic / Gemini)"]
  Graph -->|Streamable HTTP MCP| ProfileMCP["Profile MCP (:8101)"]
  Graph -->|Streamable HTTP MCP| EmailMCP["Email Finder MCP (:8102)"]
  Graph -->|Streamable HTTP MCP| MailMCP["Mail MCP (:8103)"]
  EmailMCP -->|Cached Hits & Credits| DB
  EmailMCP -.->|Prospeo / Hunter / Manual| ExtEmail["External Email APIs"]
  MailMCP -->|Mock .eml / Gmail Drafts| Outbox["backend/outbox or Gmail API"]
```

For email deliverability, warm-up, daily limits, and opt-out best practices, see [docs/SENDING_GUIDE.md](docs/SENDING_GUIDE.md).

---

## Fresh-Clone Setup (Local Dev)

### Prerequisites
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 20+ (and `npm`)
- Docker & Docker Compose (for local PostgreSQL 16) **or** an external PostgreSQL / Supabase database URL

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
Copy-Item .\frontend\.env.local.example .\frontend\.env.local
```
Edit `.env` to set `LLM_MODEL` and your provider key (for example `LLM_MODEL=google_genai:gemini-2.5-flash` with `GOOGLE_API_KEY=...`, or `OPENAI_API_KEY=...`), and optionally `HUNTER_API_KEY` / `PROSPEO_API_KEY`. Leave `MAIL_PROVIDER=mock`, `ALLOW_SEND=false`, and `EMAIL_PROVIDERS=mock` (or `hunter,manual`) for safe local testing.

### 2. Configure Database & Run Migrations
**Using Supabase / existing PostgreSQL (no Docker needed):**
Put your `DATABASE_URL` (and optionally `CHECKPOINT_DATABASE_URL` if using `CHECKPOINTER=postgres`) in `.env`, then run:

```powershell
cd backend
python -m uv sync --dev
.\.venv\Scripts\python.exe -m alembic upgrade head
cd ..
```

*(If `uv` is installed globally on `PATH`, you can use `uv sync --dev` and `uv run alembic upgrade head`. On this repo's existing `.venv`, you can skip `uv sync` and run `.\.venv\Scripts\python.exe -m alembic upgrade head` directly.)*

*(Optional) If you have Docker Desktop installed and want a local PostgreSQL container instead, run `docker compose up -d` from the repository root first.*

### 3. Install Frontend Dependencies
```powershell
cd frontend
npm install
cd ..
```

### 4. Start Everything Together (`scripts/dev.ps1`)
From the repository root on Windows PowerShell:

```powershell
.\scripts\dev.ps1
```

This launches:
- Three MCP servers (`8101` Profile, `8102` Email Finder, `8103` Mail)
- FastAPI API on <http://127.0.0.1:8000> (via `scripts/run_api.py` with `SelectorEventLoop`)
- Next.js frontend on <http://localhost:3000>

Verify health at <http://127.0.0.1:8000/api/v1/health> and API docs at <http://127.0.0.1:8000/docs>.

---

## Environment Variables Reference

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://outreach:outreach@localhost:5432/outreach` | Async SQLAlchemy DB URL (Postgres or Supabase) |
| `CHECKPOINTER` | `memory` | LangGraph checkpointer (`memory` or `postgres`) |
| `CHECKPOINT_DATABASE_URL` | `""` | Plain `postgresql://` Session Pooler URL for `AsyncPostgresSaver` |
| `MAX_RESUMES` / `MAX_UPLOAD_MB` | `5` / `5` | Per-user resume count and upload size limits |
| `STORAGE_DIR` | `./storage` | Uploaded resume file storage directory |
| `MCP_HOST` | `127.0.0.1` | Bind host for local MCP servers (`0.0.0.0` in Docker) |
| `PROFILE_MCP_PORT` / `EMAIL_MCP_PORT` / `MAIL_MCP_PORT` | `8101` / `8102` / `8103` | Streamable HTTP ports for each MCP server |
| `PROFILE_MCP_URL` / `EMAIL_MCP_URL` / `MAIL_MCP_URL` | `http://127.0.0.1:810x/mcp` | MCP endpoints consumed by LangGraph and `/health` |
| `PROFILE_PROVIDER` | `manual` | Profile MCP backend (`manual`, `mock`, `http`) |
| `EMAIL_PROVIDERS` | `hunter,manual` | Ordered lookup chain (`mock`, `prospeo`, `hunter`, `manual`, `http`) |
| `PROSPEO_API_KEY` / `HUNTER_API_KEY` | `""` | Provider API keys for Email Finder MCP |
| `PROSPEO_MONTHLY_LIMIT` / `HUNTER_MONTHLY_LIMIT` | `100` / `50` | Monthly credit caps tracked per UTC month in `provider_usage` |
| `EMAIL_CACHE_TTL_DAYS` / `NOT_FOUND_TTL_DAYS` | `30` / `7` | Cache TTLs in `email_lookup_cache` |
| `MAIL_PROVIDER` | `mock` | Mail MCP backend (`mock` writes `.eml` to `OUTBOX_DIR`, `gmail` uses Gmail API) |
| `ALLOW_SEND` | `false` | Master switch allowing real sends (`false` creates drafts only) |
| `ALLOW_RISKY_EMAILS` | `true` | Allow risky/catch-all emails to draft (requires explicit checkbox in review) |
| `MAX_URLS_PER_RUN` | `20` | Max leads accepted per run |
| `LLM_MODEL` | `openai:gpt-4o-mini` | `provider:model` string passed to `init_chat_model` |
| `LLM_DRAFT_TEMPERATURE` / `LLM_MAX_OUTPUT_TOKENS` | `0.4` / `2048` | Draft creativity and max output token limit |
| `LLM_TIMEOUT_SECONDS` / `MCP_CALL_TIMEOUT_SECONDS` / `RUN_TIMEOUT_SECONDS` | `60.0` / `20.0` / `300.0` | Per-call and run-level execution timeouts |
| `CONTACT_COOLDOWN_DAYS` | `30` | Minimum days before re-contacting the same email address |
| `MAX_EMAILS_PER_DAY` | `10` | Daily UTC cap across drafts created and emails sent |
| `PROFILE_RETENTION_DAYS` | `30` | Retention window for `scripts/purge_retention.py` |
| `RATE_LIMIT_ENABLED` / `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` | `true` / `120` / `60` | Per-IP API rate limit (`429 Retry-After`) |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | Structured JSON/text logs with `run_id`/`lead_id` and email redaction |
| `LANGCHAIN_TRACING_V2` / `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` | `false` / `""` / `outreach-agent` | Optional LangSmith trace export |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed browser origins |
| `NEXT_PUBLIC_API_URL` | `http://127.0.0.1:8000` | Frontend base URL pointing at the FastAPI server |

---

## Free-Tier Credits, Caching & Email Providers

- **Credit tracking**: Email Finder MCP tracks monthly UTC usage per provider in `provider_usage`. When usage crosses **80%** of `PROSPEO_MONTHLY_LIMIT` or `HUNTER_MONTHLY_LIMIT`, `GET /api/v1/usage` returns a `warning` and the UI highlights the credit pill in amber.
- **Lookup caching**: Results are cached in `email_lookup_cache` (`30d` hits, `7d` not-found) so repeated lookups spend **zero** credits.
- **Hunter.io**: Free accounts include API access (**50 credits/month**). Generate a key in your Hunter dashboard and set `HUNTER_API_KEY`.
- **Prospeo.io**: Prospeo's Free tier includes 100 web/extension credits, **but `POST /enrich-person` API calls require a paid plan**. Set `PROSPEO_API_KEY` only if you have API access.
- **Manual fallback (`manual`)**: Makes zero external network requests and builds a browser link (`https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=...`) for the user to look up manually.

### Plugging In Custom Providers
- **Profile enrichment (`PROFILE_PROVIDER=http`)**: Set `PROFILE_API_BASE_URL` and `PROFILE_API_KEY`; adjust field mapping in `backend/mcp_servers/profile_mapping.py`.
- **Email finder (`prospeo`, `hunter`, or `http`)**: Single-file response mappers live in `backend/mcp_servers/prospeo_mapping.py`, `backend/mcp_servers/hunter_mapping.py`, and `backend/mcp_servers/email_mapping.py`.
- **LLM provider**: Change `LLM_MODEL` (e.g. `anthropic:claude-sonnet-4-5` or `google_genai:gemini-2.5-flash`), install the corresponding `langchain-*` package in `backend/`, and set its API key in `.env`.
- **Gmail OAuth (`MAIL_PROVIDER=gmail`)**: Enable Gmail API (`gmail.compose` scope), place your OAuth Desktop client JSON at `backend/secrets/gmail_credentials.json`, and run `.\backend\.venv\Scripts\python.exe .\scripts\gmail_auth.py`.

---

## Safety, Privacy & Maintenance Operations

- **Sending Safety (`/safety` UI & `/api/v1/do-not-contact`)**:
  - Block specific emails or full domains (`do_not_contact` table); applies to API-found and manually entered emails alike.
  - Contact cooldown (`CONTACT_COOLDOWN_DAYS`) skips recipients already logged in `contact_log`.
  - Daily cap (`MAX_EMAILS_PER_DAY`) stops excess draft/send operations and shows remaining quota in the navbar and `/safety`.
- **Email Cache Cleanup Script**:
  ```powershell
  .\backend\.venv\Scripts\python.exe .\scripts\cleanup_email_cache.py --dry-run
  .\backend\.venv\Scripts\python.exe .\scripts\cleanup_email_cache.py
  ```
- **Privacy Retention Script** (redacts stored `profile`, `person`, `user_notes`, user-entered fields on `leads`, and expired/old `email_lookup_cache` rows older than `PROFILE_RETENTION_DAYS`):
  ```powershell
  .\backend\.venv\Scripts\python.exe .\scripts\purge_retention.py --days 30 --dry-run
  .\backend\.venv\Scripts\python.exe .\scripts\purge_retention.py --days 30
  ```

---

## Production Deployment (Docker Compose + External Supabase)

`docker-compose.prod.yml` runs the 3 MCP servers, FastAPI backend, and Next.js frontend against your external Supabase PostgreSQL URL (set `DATABASE_URL` and `CHECKPOINT_DATABASE_URL` in `.env` using Supabase's **Session Pooler** connection string):

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

---

## Testing & Verification

### Backend
```powershell
cd backend
.\.venv\Scripts\python.exe -m ruff check app mcp_servers tests ..\scripts
.\.venv\Scripts\python.exe -m pytest -v
```

### Frontend
```powershell
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

---

## Windows Troubleshooting

1. **`psycopg` async fails with `ProactorEventLoop` error**: Always start the API via `.\backend\.venv\Scripts\python.exe .\scripts\run_api.py` (or `.\scripts\dev.ps1`), which enforces `asyncio.SelectorEventLoop`.
2. **PowerShell blocks `.ps1` execution**: Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once in PowerShell.
3. **`next build` fails with `EPERM: operation not permitted, mkdir` inside OneDrive folders**: Pause OneDrive syncing or delete `frontend\.next` (`Remove-Item -Recurse -Force frontend\.next`) and rerun `npm run build`.
4. **Gmail token errors (`invalid_grant`)**: Delete `backend\secrets\gmail_token.json` and re-run `.\backend\.venv\Scripts\python.exe .\scripts\gmail_auth.py`.
