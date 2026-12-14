// Component tests for NeedsInputLeadCard (late email & profile details form with mocked API).
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NeedsInputLeadCard } from "@/components/needs-input-lead-card";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    submitLeadEmail: vi.fn(),
  };
});

function makeNeedsEmailLead(overrides: Partial<api.LeadResponse> = {}): api.LeadResponse {
  return {
    id: "lead-2",
    run_id: "run-9",
    url: "https://www.linkedin.com/in/notfound-alex",
    user_name: "Alex Rivera",
    user_company: null,
    user_title: null,
    user_email: null,
    user_notes: null,
    profile: null,
    email: null,
    email_status: "not_found",
    email_provider: "manual",
    email_source: "manual",
    manual_lookup_url:
      "https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=https%3A%2F%2Fwww.linkedin.com%2Fin%2Fnotfound-alex",
    person: null,
    status: "needs_email",
    skip_reason: "No email found by configured providers.",
    selected_resume_id: null,
    resume_reason: null,
    resume_confidence: null,
    hooks: [],
    subject: null,
    body: null,
    critique_notes: [],
    error: null,
    mail_draft_id: null,
    sent_at: null,
    updated_at: "2026-12-08T10:10:00Z",
    ...overrides,
  };
}

describe("NeedsInputLeadCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders the Mailmeteor lookup link and submits email/details to POST /email", async () => {
    const user = userEvent.setup();
    const onLeadUpdated = vi.fn();
    const draftedLead = makeNeedsEmailLead({
      email: "alex@example.io",
      email_status: "user_provided",
      status: "drafted",
      subject: "Backend Engineer at ExampleCo",
      body: "Hi Alex, reaching out regarding...",
    });
    vi.mocked(api.submitLeadEmail).mockResolvedValueOnce(draftedLead);

    render(
      <NeedsInputLeadCard
        runId="run-9"
        lead={makeNeedsEmailLead()}
        onLeadUpdated={onLeadUpdated}
      />,
    );

    const lookupLink = screen.getByRole("link", { name: /Look up email/i });
    expect(lookupLink).toHaveAttribute(
      "href",
      "https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=https%3A%2F%2Fwww.linkedin.com%2Fin%2Fnotfound-alex",
    );
    expect(lookupLink).toHaveAttribute("target", "_blank");

    await user.type(screen.getByLabelText("Email"), "alex@example.io");
    await user.type(screen.getByLabelText("Company"), "ExampleCo");
    await user.type(screen.getByLabelText("Title"), "Staff Engineer");
    await user.type(screen.getByLabelText("Notes (optional)"), "Leads distributed storage.");

    await user.click(screen.getByRole("button", { name: "Use these details" }));

    await waitFor(() => {
      expect(api.submitLeadEmail).toHaveBeenCalledWith("run-9", "lead-2", {
        email: "alex@example.io",
        name: "Alex Rivera",
        company: "ExampleCo",
        title: "Staff Engineer",
        notes: "Leads distributed storage.",
      });
    });
    expect(onLeadUpdated).toHaveBeenCalledWith(draftedLead);
  });

  it("surfaces backend validation errors cleanly when submission fails", async () => {
    const user = userEvent.setup();
    const onLeadUpdated = vi.fn();
    vi.mocked(api.submitLeadEmail).mockRejectedValueOnce(
      new api.ApiError(422, "Invalid email address: not-an-email"),
    );

    render(
      <NeedsInputLeadCard
        runId="run-9"
        lead={makeNeedsEmailLead()}
        onLeadUpdated={onLeadUpdated}
      />,
    );

    await user.type(screen.getByLabelText("Email"), "not-an-email");
    await user.click(screen.getByRole("button", { name: "Use these details" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Invalid email address: not-an-email",
      );
    });
    expect(onLeadUpdated).not.toHaveBeenCalled();
  });
});
