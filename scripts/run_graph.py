"""CLI runner executing the LangGraph outreach pipeline and printing drafts and usage."""

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.build_graph import build_graph  # noqa: E402
from app.agent.mcp_client import get_tool_by_name  # noqa: E402
from app.agent.resumes import load_user_resumes  # noqa: E402
from app.agent.state import AgentState, Lead, LeadInput, ResumeInfo  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import async_session_factory  # noqa: E402


def _load_leads_from_file(file_path: Path) -> list[LeadInput]:
    suffix = file_path.suffix.lower()
    if suffix == ".json":
        raw = json.loads(file_path.read_text(encoding="utf-8"))
        return [LeadInput(**row) for row in raw]
    if suffix == ".csv":
        leads: list[LeadInput] = []
        with file_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                leads.append(
                    LeadInput(
                        url=row.get("url") or "",
                        name=row.get("name") or None,
                        company=row.get("company") or None,
                        title=row.get("title") or None,
                        email=row.get("email") or None,
                        notes=row.get("notes") or None,
                    )
                )
        return leads
    raise ValueError(f"Unsupported input file format: {file_path.suffix} (use .csv or .json)")


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def _fmt(cols: list[str]) -> str:
        return " | ".join(col.ljust(widths[idx]) for idx, col in enumerate(cols))

    print(_fmt(headers))
    print("-+-".join("-" * w for w in widths))
    for row in rows:
        print(_fmt(row))


async def _run(args: argparse.Namespace) -> None:
    lead_inputs: list[LeadInput] = []
    if args.urls:
        lead_inputs.extend(LeadInput(url=u) for u in args.urls)
    if args.input:
        lead_inputs.extend(_load_leads_from_file(Path(args.input)))

    if not lead_inputs:
        raise SystemExit("Provide --urls or --input with at least one lead.")

    resumes: list[ResumeInfo] = []
    try:
        async with async_session_factory() as session:
            resumes = await load_user_resumes(session, settings.DEV_USER_ID)
    except Exception as exc:
        print(f"Warning: could not load resumes from DB ({type(exc).__name__}); continuing empty.")

    resume_labels = {str(r.id): r.label for r in resumes}

    run_id = uuid4().hex
    initial_state: AgentState = {
        "run_id": run_id,
        "role": args.role,
        "job_description": args.job_description,
        "tone": args.tone,
        "resume_mode": args.resume_mode,
        "pinned_resume_id": args.pinned_resume_id,
        "resumes": resumes,
        "lead_inputs": lead_inputs,
        "leads": {},
    }

    graph = build_graph()
    final_state = await graph.ainvoke(
        initial_state,
        config={"configurable": {"thread_id": run_id}},
    )

    leads: dict[str, Lead] = final_state["leads"]
    print(f"\n=== Run {run_id} | Role: {args.role} | Resumes loaded: {len(resumes)} ===\n")

    rows: list[list[str]] = []
    for lead in leads.values():
        reason = lead.error or lead.skip_reason or ""
        resume_label = (
            resume_labels.get(lead.selected_resume_id, lead.selected_resume_id)
            if lead.selected_resume_id
            else ""
        )
        conf_text = (
            f"{lead.resume_confidence:.2f}"
            if lead.resume_confidence is not None
            else ""
        )
        rows.append(
            [
                lead.url,
                lead.profile.name or "",
                lead.profile.company or "",
                lead.email or "",
                lead.email_status or "",
                lead.email_provider or "",
                str(lead.status.value),
                resume_label,
                conf_text,
                str(len(lead.hooks)),
                str(len(lead.critique_issues)),
                reason,
                lead.manual_lookup_url or "",
            ]
        )

    headers = [
        "url",
        "name",
        "company",
        "email",
        "email_status",
        "provider",
        "status",
        "resume",
        "conf",
        "hooks",
        "issues",
        "reason",
        "manual_link",
    ]
    _print_table(headers, rows)

    print("\n=== Lead Details & Drafts ===")
    for lead in leads.values():
        if lead.selected_resume_id or lead.draft or lead.critique_issues:
            res_name = resume_labels.get(lead.selected_resume_id or "", lead.selected_resume_id)
            print(f"\n--- {lead.profile.name or lead.url} ({lead.status.value}) ---")
            if lead.selected_resume_id:
                print(
                    f"Resume: {res_name} (confidence={lead.resume_confidence}) "
                    f"- {lead.resume_reason}"
                )
            print(f"Hooks ({len(lead.hooks)}): {[h.hook for h in lead.hooks]}")
            if lead.critique_issues:
                print(f"Critique issues: {lead.critique_issues}")
            if lead.draft:
                print(f"Subject: {lead.draft.subject}")
                print(f"Body:\n{lead.draft.body}")

    print("\n=== Credit Usage Summary ===")
    try:
        usage_tool = await get_tool_by_name("get_credit_usage")
        raw_usage = await usage_tool.ainvoke({})
        if isinstance(raw_usage, list):
            for item in raw_usage:
                text = item.get("text") if isinstance(item, dict) else str(item)
                print(text)
        else:
            print(json.dumps(raw_usage, indent=2))
    except Exception as exc:
        print(f"Could not fetch credit usage from Email MCP: {exc}")


def main() -> None:
    """Parse CLI arguments and execute the LangGraph outreach pipeline."""
    parser = argparse.ArgumentParser(description="Run Outreach Agent LangGraph pipeline.")
    parser.add_argument("--urls", nargs="+", help="One or more LinkedIn /in/ URLs.")
    parser.add_argument("--input", help="Path to CSV or JSON file of leads.")
    parser.add_argument("--role", required=True, help="Target job role.")
    parser.add_argument("--job-description", default=None, help="Optional job description.")
    parser.add_argument("--tone", default="professional", help="Outreach tone.")
    parser.add_argument(
        "--resume-mode",
        choices=["auto", "pinned"],
        default="auto",
        help="Resume selection mode.",
    )
    parser.add_argument("--pinned-resume-id", default=None, help="Resume UUID when pinned.")
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
