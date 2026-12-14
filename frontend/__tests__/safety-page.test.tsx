// Component tests for SafetyPage (do-not-contact form, quota display, and >80% credit warnings).
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SafetyPage from "@/app/safety/page";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    listDoNotContact: vi.fn(),
    addDoNotContact: vi.fn(),
    deleteDoNotContact: vi.fn(),
    getRuntimeConfig: vi.fn(),
    getUsage: vi.fn(),
  };
});

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("SafetyPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getRuntimeConfig).mockResolvedValue({
      allow_send: false,
      allow_risky_emails: true,
      max_emails_per_day: 10,
      emails_used_today: 3,
      emails_remaining_today: 7,
      contact_cooldown_days: 30,
    });
    vi.mocked(api.getUsage).mockResolvedValue([
      {
        provider: "prospeo",
        month: "2026-12",
        used: 85,
        limit: 100,
        remaining: 15,
        percent_used: 85,
        warning: "Prospeo usage is above 80% (85/100 credits used).",
      },
    ]);
  });

  it("displays daily quota, >80% credit warning, and adds a blocked entry", async () => {
    const user = userEvent.setup();
    vi.mocked(api.listDoNotContact).mockResolvedValue([
      {
        id: "dnc-1",
        user_id: "u1",
        entry_type: "domain",
        value: "spam.io",
        reason: "Bounced",
        created_at: "2026-12-08T10:00:00Z",
      },
    ]);
    vi.mocked(api.addDoNotContact).mockResolvedValueOnce({
      id: "dnc-2",
      user_id: "u1",
      entry_type: "email",
      value: "nope@acme.com",
      reason: "Opt-out",
      created_at: "2026-12-09T00:00:00Z",
    });

    renderWithQuery(<SafetyPage />);

    await waitFor(() => {
      expect(screen.getByText("7 / 10 remaining")).toBeInTheDocument();
    });
    expect(screen.getByText("Prospeo usage is above 80% (85/100 credits used).")).toBeInTheDocument();
    expect(screen.getByText("spam.io")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Email or domain"), "nope@acme.com");
    await user.type(screen.getByLabelText("Reason (optional)"), "Opt-out");
    await user.click(screen.getByRole("button", { name: "Block" }));

    await waitFor(() => {
      expect(api.addDoNotContact).toHaveBeenCalledWith({
        value: "nope@acme.com",
        reason: "Opt-out",
      });
    });
  });
});
