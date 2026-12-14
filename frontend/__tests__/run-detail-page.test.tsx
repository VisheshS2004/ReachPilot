// Integration-style component tests for /runs/[id]: bulk approve non-risky, confirm dialog, allow_send flag, and results panel.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RunDetailPage from "@/app/runs/[id]/page";
import * as api from "@/lib/api";

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "run-42" }),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getRun: vi.fn(),
    listResumes: vi.fn(),
    getRuntimeConfig: vi.fn(),
    getUsage: vi.fn(),
    reviewRun: vi.fn(),
  };
});

class MockEventSource {
  readyState = 1;
  onopen: (() => void) | null = null;
  addEventListener = vi.fn();
  close = vi.fn();
}

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("RunDetailPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("EventSource", MockEventSource);
    vi.mocked(api.getUsage).mockResolvedValue([]);
    vi.mocked(api.listResumes).mockResolvedValue([
      {
        id: "res-1",
        user_id: "u1",
        label: "Backend Resume",
        filename: "backend.pdf",
        mime_type: "application/pdf",
        candidate_name: "Alex Dev",
        summary: "Backend systems",
        skills: ["Python"],
        domains: ["SaaS"],
        is_default: true,
        created_at: "2026-12-08T10:00:00Z",
        updated_at: "2026-12-08T10:00:00Z",
      },
    ]);
  });

  it("approves only non-risky leads with 'Approve all ready', hides send toggle when allow_send=false, submits review, and shows results", async () => {
    const user = userEvent.setup();

    const awaitingRun: api.RunDetailResponse = {
      id: "run-42",
      user_id: "u1",
      role: "Senior Backend Engineer",
      job_description: null,
      tone: "formal",
      resume_mode: "auto",
      pinned_resume_id: null,
      status: "awaiting_review",
      send_mode: "draft",
      created_at: "2026-12-08T10:00:00Z",
      completed_at: null,
      leads: [
        {
          id: "lead-verified",
          run_id: "run-42",
          url: "https://www.linkedin.com/in/jane-doe",
          user_name: "Jane Doe",
          user_company: "Acme",
          user_title: "VP Eng",
          user_email: null,
          user_notes: null,
          profile: { name: "Jane Doe", company: "Acme", title: "VP Eng" },
          email: "jane@acme.com",
          email_status: "verified",
          email_provider: "mock",
          email_source: "api",
          manual_lookup_url: null,
          person: null,
          status: "drafted",
          skip_reason: null,
          selected_resume_id: "res-1",
          resume_reason: "Best match",
          resume_confidence: 0.9,
          hooks: [],
          subject: "Hello Jane",
          body: "Hi Jane,\n\nQuick note.",
          critique_notes: [],
          error: null,
          mail_draft_id: null,
          sent_at: null,
          updated_at: "2026-12-08T10:01:00Z",
        },
        {
          id: "lead-risky",
          run_id: "run-42",
          url: "https://www.linkedin.com/in/risky-sam",
          user_name: "Sam Risk",
          user_company: "Beta",
          user_title: "CTO",
          user_email: null,
          user_notes: null,
          profile: { name: "Sam Risk", company: "Beta", title: "CTO" },
          email: "sam@beta.io",
          email_status: "risky",
          email_provider: "mock",
          email_source: "api",
          manual_lookup_url: null,
          person: null,
          status: "drafted",
          skip_reason: null,
          selected_resume_id: "res-1",
          resume_reason: "Best match",
          resume_confidence: 0.85,
          hooks: [],
          subject: "Hello Sam",
          body: "Hi Sam,\n\nQuick note.",
          critique_notes: [],
          error: null,
          mail_draft_id: null,
          sent_at: null,
          updated_at: "2026-12-08T10:01:00Z",
        },
      ],
    };

    const completedRun: api.RunDetailResponse = {
      ...awaitingRun,
      status: "completed",
      completed_at: "2026-12-08T10:05:00Z",
      leads: [
        {
          ...awaitingRun.leads[0],
          status: "draft_created",
          mail_draft_id: "draft-001",
        },
        {
          ...awaitingRun.leads[1],
          status: "skipped",
          skip_reason: "Skipped during human review.",
        },
      ],
    };

    vi.mocked(api.getRuntimeConfig).mockResolvedValue({
      allow_send: false,
      allow_risky_emails: true,
    });
    vi.mocked(api.getRun).mockResolvedValueOnce(awaitingRun).mockResolvedValue(completedRun);
    vi.mocked(api.reviewRun).mockResolvedValueOnce(completedRun);

    renderWithQuery(<RunDetailPage />);

    await waitFor(() => {
      expect(screen.getByText("Review outreach drafts")).toBeInTheDocument();
    });

    expect(
      screen.queryByText(/Send immediately \(instead of saving drafts\)/i),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve all ready" }));

    const submitBtn = screen.getByRole("button", {
      name: "Create Gmail drafts for 1 approved",
    });
    expect(submitBtn).toBeEnabled();
    await user.click(submitBtn);

    expect(screen.getByText("Confirm creating Gmail drafts")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create 1 draft(s)" }));

    await waitFor(() => {
      expect(api.reviewRun).toHaveBeenCalledWith("run-42", {
        decisions: [
          expect.objectContaining({
            lead_id: "lead-verified",
            action: "approve",
          }),
          expect.objectContaining({
            lead_id: "lead-risky",
            action: "skip",
          }),
        ],
        send_mode: "draft",
      });
    });

    await waitFor(() => {
      expect(screen.getByText("Gmail Drafts ready")).toBeInTheDocument();
    });
    expect(screen.getByText("Draft created")).toBeInTheDocument();
    expect(screen.getByText("Draft ID: draft-001")).toBeInTheDocument();
  });

  it("shows Send option defaulting to off when GET /config reports allow_send=true", async () => {
    vi.mocked(api.getRuntimeConfig).mockResolvedValue({
      allow_send: true,
      allow_risky_emails: true,
    });
    vi.mocked(api.getRun).mockResolvedValue({
      id: "run-42",
      user_id: "u1",
      role: "Senior Backend Engineer",
      job_description: null,
      tone: "formal",
      resume_mode: "auto",
      pinned_resume_id: null,
      status: "awaiting_review",
      send_mode: "draft",
      created_at: "2026-12-08T10:00:00Z",
      completed_at: null,
      leads: [
        {
          id: "lead-1",
          run_id: "run-42",
          url: "https://www.linkedin.com/in/jane-doe",
          user_name: "Jane Doe",
          user_company: "Acme",
          user_title: "VP Eng",
          user_email: null,
          user_notes: null,
          profile: { name: "Jane Doe" },
          email: "jane@acme.com",
          email_status: "verified",
          email_provider: "mock",
          email_source: "api",
          manual_lookup_url: null,
          person: null,
          status: "drafted",
          skip_reason: null,
          selected_resume_id: "res-1",
          resume_reason: "Best match",
          resume_confidence: 0.9,
          hooks: [],
          subject: "Hello Jane",
          body: "Hi Jane",
          critique_notes: [],
          error: null,
          mail_draft_id: null,
          sent_at: null,
          updated_at: "2026-12-08T10:01:00Z",
        },
      ],
    });

    renderWithQuery(<RunDetailPage />);

    const sendCheckbox = await screen.findByLabelText(
      /Send immediately \(instead of saving drafts\)/i,
    );
    expect(sendCheckbox).not.toBeChecked();
  });
});
