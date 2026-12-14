// Safety & Do-Not-Contact management page plus daily sending quota and credit warnings.
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { hasHighCreditUsage } from "@/components/credit-usage-badge";
import { Alert, Badge, Button, Card } from "@/components/ui";
import {
  addDoNotContact,
  deleteDoNotContact,
  getRuntimeConfig,
  getUsage,
  listDoNotContact,
} from "@/lib/api";

export default function SafetyPage() {
  const queryClient = useQueryClient();
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const {
    data: entries = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["do-not-contact"],
    queryFn: listDoNotContact,
  });

  const { data: config } = useQuery({
    queryKey: ["runtime-config"],
    queryFn: getRuntimeConfig,
    retry: false,
  });

  const { data: usage = [] } = useQuery({
    queryKey: ["credit-usage"],
    queryFn: getUsage,
    retry: false,
  });

  const highUsage = hasHighCreditUsage(usage);

  const handleAdd = async (event: FormEvent) => {
    event.preventDefault();
    if (!value.trim()) {
      setFormError("Enter an email address or domain to block.");
      return;
    }

    setSubmitting(true);
    setFormError(null);
    try {
      await addDoNotContact({
        value: value.trim(),
        reason: reason.trim() || null,
      });
      setValue("");
      setReason("");
      await queryClient.invalidateQueries({ queryKey: ["do-not-contact"] });
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to add entry.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    setDeletingId(id);
    try {
      await deleteDoNotContact(id);
      await queryClient.invalidateQueries({ queryKey: ["do-not-contact"] });
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to remove entry.");
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Sending Safety</h1>
        <p className="mt-1 text-sm text-slate-600">
          Manage your Do-Not-Contact suppression list and review daily quotas and credit usage.
        </p>
      </div>

      {highUsage.length > 0 && (
        <Alert tone="warning" title="Email finder credit warning">
          <ul className="mt-1 list-disc pl-4 space-y-0.5 text-xs">
            {highUsage.map((item) => (
              <li key={item.provider}>
                {item.warning ||
                  `${item.provider} has exceeded 80% of its monthly limit (${item.used}/${item.limit}).`}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {config && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Card className="p-4">
            <div className="text-xs font-medium text-slate-500">Daily outreach quota</div>
            <div className="mt-1 text-xl font-semibold text-slate-900">
              {config.emails_remaining_today ?? 0} / {config.max_emails_per_day ?? 10} remaining
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Approved drafts created or sent today ({config.emails_used_today ?? 0} used).
            </p>
          </Card>

          <Card className="p-4">
            <div className="text-xs font-medium text-slate-500">Contact cooldown window</div>
            <div className="mt-1 text-xl font-semibold text-slate-900">
              {config.contact_cooldown_days ?? 30} days
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Recipients contacted within this window are automatically skipped.
            </p>
          </Card>
        </div>
      )}

      <Card className="p-5 space-y-4">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Add to Do-Not-Contact list</h2>
          <p className="mt-0.5 text-xs text-slate-600">
            Blocks both API-discovered and manually entered emails matching the email or domain.
          </p>
        </div>

        {formError && <Alert tone="error">{formError}</Alert>}

        <form onSubmit={handleAdd} className="grid gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
          <div>
            <label htmlFor="dnc-value" className="block text-xs font-medium text-slate-700">
              Email or domain
            </label>
            <input
              id="dnc-value"
              type="text"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="person@company.com or company.com"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base sm:text-sm text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
              required
            />
          </div>

          <div>
            <label htmlFor="dnc-reason" className="block text-xs font-medium text-slate-700">
              Reason (optional)
            </label>
            <input
              id="dnc-reason"
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Requested opt-out"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base sm:text-sm text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
            />
          </div>

          <Button type="submit" disabled={submitting} className="w-full md:w-auto">
            {submitting ? "Adding..." : "Block"}
          </Button>
        </form>
      </Card>

      {isLoading && (
        <Card className="animate-pulse p-5 space-y-2">
          <div className="h-5 w-40 rounded bg-slate-200" />
          <div className="h-4 w-64 rounded bg-slate-100" />
        </Card>
      )}

      {isError && (
        <Alert tone="error" title="Could not load do-not-contact list">
          <p>{error instanceof Error ? error.message : "Unknown backend error."}</p>
          <Button variant="secondary" size="sm" className="mt-2" onClick={() => refetch()}>
            Retry
          </Button>
        </Alert>
      )}

      {!isLoading && !isError && (
        <Card className="overflow-hidden">
          <div className="border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-slate-900">
              Blocked entries ({entries.length})
            </h2>
          </div>

          {entries.length === 0 ? (
            <div className="p-6 text-sm text-slate-500">
              No blocked emails or domains yet.
            </div>
          ) : (
            <div>
              <div className="hidden md:grid md:grid-cols-[100px_1fr_1fr_auto] gap-4 bg-slate-50 px-4 py-2.5 text-xs font-medium text-slate-600 border-b border-slate-200">
                <div>Type</div>
                <div>Value</div>
                <div>Reason</div>
                <div className="text-right">Action</div>
              </div>
              <ul className="divide-y divide-slate-200 bg-white">
                {entries.map((entry) => (
                  <li
                    key={entry.id}
                    className="grid gap-2 p-4 md:grid-cols-[100px_1fr_1fr_auto] md:items-center md:gap-4"
                  >
                    <div className="flex items-center justify-between gap-2 md:block">
                      <Badge tone={entry.entry_type === "email" ? "info" : "neutral"}>
                        {entry.entry_type}
                      </Badge>
                    </div>
                    <div className="font-mono text-xs text-slate-900 break-all">{entry.value}</div>
                    <div className="text-xs text-slate-600 break-words">
                      {entry.reason || "—"}
                    </div>
                    <div className="pt-1 md:pt-0 md:text-right">
                      <Button
                        variant="danger"
                        size="sm"
                        className="w-full md:w-auto"
                        disabled={deletingId === entry.id}
                        onClick={() => handleDelete(entry.id)}
                      >
                        {deletingId === entry.id ? "Removing..." : "Remove"}
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
