"""Evaluate select_resume accuracy across 6 fixture profiles x 3 resumes with a real LLM."""

import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.nodes.select_resume import select_resume  # noqa: E402
from app.agent.state import (  # noqa: E402
    Lead,
    LeadInput,
    LeadProfile,
    LeadStatus,
    LeadSubgraphState,
    ResumeInfo,
)

FIXTURES_PATH = BACKEND_DIR / "tests" / "evals" / "selection_fixtures.json"


async def main() -> None:
    """Evaluate resume selection accuracy using the configured real LLM."""
    data = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    resumes = [ResumeInfo(**r) for r in data["resumes"]]
    label_by_id = {str(r.id): r.label for r in resumes}

    correct = 0
    total = len(data["cases"])
    for idx, case in enumerate(data["cases"], start=1):
        url = f"https://www.linkedin.com/in/eval-lead-{idx}"
        lead = Lead(
            lead_id=f"eval_{idx}",
            input=LeadInput(
                url=url,
                title=case["title"],
                company=case["company"],
                notes=case["notes"],
            ),
            url=url,
            profile=LeadProfile(
                name=f"Eval Lead {idx}",
                first_name="Eval",
                title=case["title"],
                company=case["company"],
                notes=case["notes"],
                allowed_text=(
                    f"Title: {case['title']}\n"
                    f"Company: {case['company']}\n"
                    f"Notes: {case['notes']}"
                ),
            ),
            status=LeadStatus.PROFILE_READY,
        )
        sub_state: LeadSubgraphState = {
            "lead": lead,
            "role": case["role"],
            "job_description": None,
            "tone": "professional",
            "resume_mode": "auto",
            "pinned_resume_id": None,
            "resumes": resumes,
        }
        out = await select_resume(sub_state)
        updated = out["lead"]
        chosen_label = label_by_id.get(updated.selected_resume_id or "", "unknown")
        is_hit = chosen_label == case["expected_label"]
        if is_hit:
            correct += 1
        print(
            f"[{idx}/{total}] {'PASS' if is_hit else 'FAIL'} | "
            f"expected='{case['expected_label']}' got='{chosen_label}' "
            f"(conf={updated.resume_confidence}) | reason={updated.resume_reason}"
        )

    accuracy = (correct / total) * 100 if total else 0.0
    print(f"\nAccuracy: {correct}/{total} ({accuracy:.1f}%)")


if __name__ == "__main__":
    asyncio.run(main())
