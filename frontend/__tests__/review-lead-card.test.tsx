// Component tests for ReviewLeadCard: draft edits, resume override, approve/skip state, and risky gating.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReviewLeadCard } from "@/components/review-lead-card";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    regenerateLead: vi.fn(),
    approveLateLead: vi.fn(),
  };
});

const RESUMES: api.ResumeListItem[] = [
  {
    id: "res-1",
    user_id: "user-1",
    label: "Backend Resume",
    filename: "backend.pdf",
    mime_type: "application/pdf",
    candidate_name: "Alex Dev",
    summary: "Backend systems engineer.",
    skills: ["Python", "FastAPI"],
    domains: ["SaaS"],
    is_default: true,
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
  },
  {
    id: "res-2",
    user_id: "user-1",
    label: "Platform Resume",
    filename: "platform.pdf",
    mime_type: "application/pdf",
    candidate_name: "Alex Dev",
    summary: "Platform reliability engineer.",
    skills: ["Kubernetes", "Go"],
    domains: ["Infra"],
    is_default: false,
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
  },
];

function makeLead(overrides: Partial<api.LeadResponse> = {}): api.LeadResponse {
  return {
    id: "lead-1",
    run_id: "run-1",
    url: "https://www.linkedin.com/in/jane-doe",
    user_name: "Jane Doe",
    user_company: "Acme Corp",
    user_title: "Engineering Manager",
    user_email: null,
    user_notes: null,
    profile: {
      name: "Jane Doe",
      first_name: "Jane",
      title: "Engineering Manager",
      company: "Acme Corp",
    },
    email: "jane@acme.com",
    email_status: "verified",
    email_provider: "mock",
    email_source: "api",
    manual_lookup_url: null,
    person: null,
    status: "drafted",
    skip_reason: null,
    selected_resume_id: "res-1",
    resume_reason: "Strong Python and FastAPI match",
    resume_confidence: 0.91,
    hooks: [{ hook: "Scaling payments", evidence: "Built Acme ledger pipeline" }],
    subject: "Quick note about Backend Engineer role",
    body: "Hi Jane,\n\nI saw your work on Acme ledger pipeline. Attached is my resume.\n\nBest,\nAlex",
    critique_notes: [],
    error: null,
    mail_draft_id: null,
    sent_at: null,
    updated_at: "2026-12-08T10:05:00Z",
    ...overrides,
  };
}

describe("ReviewLeadCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("edits subject/body text, triggers length warnings, and emits approve/skip states", async () => {
    const user = userEvent.setup();
    const onDecisionChange = vi.fn();
    const onLeadUpdated = vi.fn();

    render(
      <ReviewLeadCard
        runId="run-1"
        lead={makeLead()}
        resumes={RESUMES}
        mode="batch"
        decision="pending"
        onDecisionChange={onDecisionChange}
        onLeadUpdated={onLeadUpdated}
      />,
    );

    expect(screen.getByText("Verified")).toBeInTheDocument();
    expect(screen.getByText("Hooks used")).toBeInTheDocument();

    const subjectInput = screen.getByLabelText("Subject");
    const longSubject = "A very long outreach email subject line exceeding sixty characters easily";
    fireEvent.change(subjectInput, { target: { value: longSubject } });
    expect(screen.getByText(/over 60-char limit/i)).toBeInTheDocument();

    const bodyInput = screen.getByLabelText("Email body");
    const longBody = Array.from({ length: 125 }, (_, i) => `word${i}`).join(" ");
    fireEvent.change(bodyInput, { target: { value: longBody } });
    expect(screen.getByText(/over 120-word target/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecisionChange).toHaveBeenCalledWith(
      "lead-1",
      "approved",
      expect.objectContaining({
        subject: longSubject,
        body: longBody,
        resumeId: "res-1",
        acknowledgeRisky: false,
      }),
    );

    await user.click(screen.getByRole("button", { name: "Skip" }));
    expect(onDecisionChange).toHaveBeenCalledWith(
      "lead-1",
      "skipped",
      expect.objectContaining({
        subject: longSubject,
      }),
    );
  });

  it("overrides the selected resume and re-drafts via POST regenerate", async () => {
    const user = userEvent.setup();
    const onLeadUpdated = vi.fn();
    const regeneratedLead = makeLead({
      selected_resume_id: "res-2",
      subject: "Updated Platform Subject",
      body: "Updated Platform Body",
      updated_at: "2026-12-08T10:06:00Z",
    });
    vi.mocked(api.regenerateLead).mockResolvedValueOnce(regeneratedLead);

    render(
      <ReviewLeadCard
        runId="run-1"
        lead={makeLead({ hooks: [], status: "needs_attention", critique_notes: ["Too generic"] })}
        resumes={RESUMES}
        mode="batch"
        onLeadUpdated={onLeadUpdated}
      />,
    );

    expect(screen.queryByText("Hooks used")).not.toBeInTheDocument();
    expect(screen.getByText("Critique warnings")).toBeInTheDocument();
    expect(screen.getByText("Too generic")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Override resume"), "res-2");
    await user.click(screen.getByRole("button", { name: "Re-draft with this resume" }));

    await waitFor(() => {
      expect(api.regenerateLead).toHaveBeenCalledWith("run-1", "lead-1", {
        instruction: null,
        resume_id: "res-2",
      });
    });
    expect(onLeadUpdated).toHaveBeenCalledWith(regeneratedLead);
    expect(screen.getByLabelText("Subject")).toHaveValue("Updated Platform Subject");
    expect(screen.getByLabelText("Email body")).toHaveValue("Updated Platform Body");
  });

  it("gates approval for risky emails until bounce checkbox is ticked (batch and late modes)", async () => {
    const user = userEvent.setup();
    const onDecisionChange = vi.fn();
    const onLeadUpdated = vi.fn();

    const { rerender } = render(
      <ReviewLeadCard
        runId="run-1"
        lead={makeLead({ email_status: "risky" })}
        resumes={RESUMES}
        mode="batch"
        onDecisionChange={onDecisionChange}
        onLeadUpdated={onLeadUpdated}
      />,
    );

    expect(screen.getByText("Risky")).toBeInTheDocument();
    const batchApprove = screen.getByRole("button", { name: "Approve" });
    expect(batchApprove).toBeDisabled();

    await user.click(screen.getByLabelText("I understand this email may bounce"));
    expect(batchApprove).toBeEnabled();
    await user.click(batchApprove);
    expect(onDecisionChange).toHaveBeenCalledWith(
      "lead-1",
      "approved",
      expect.objectContaining({ acknowledgeRisky: true }),
    );

    // Also verify late-lead approval submits acknowledge_risky=true when ticked
    const approvedLateLead = makeLead({
      email_status: "risky",
      status: "draft_created",
      mail_draft_id: "draft-123",
    });
    vi.mocked(api.approveLateLead).mockResolvedValueOnce(approvedLateLead);

    rerender(
      <ReviewLeadCard
        runId="run-1"
        lead={makeLead({ email_status: "risky" })}
        resumes={RESUMES}
        mode="late"
        onLeadUpdated={onLeadUpdated}
      />,
    );

    const lateApprove = screen.getByRole("button", { name: "Approve & create draft" });
    expect(lateApprove).toBeEnabled(); // checkbox state carried from earlier tick
    await user.click(lateApprove);

    await waitFor(() => {
      expect(api.approveLateLead).toHaveBeenCalledWith("run-1", "lead-1", {
        subject: "Quick note about Backend Engineer role",
        body: "Hi Jane,\n\nI saw your work on Acme ledger pipeline. Attached is my resume.\n\nBest,\nAlex",
        resume_id: "res-1",
        acknowledge_risky: true,
        send_mode: undefined,
      });
    });
    expect(onLeadUpdated).toHaveBeenCalledWith(approvedLateLead);
  });
});
