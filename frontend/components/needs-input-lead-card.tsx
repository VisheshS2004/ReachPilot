// Card for leads needing manual email or profile details before drafting.
"use client";

import { useState, type FormEvent } from "react";

import { Alert, Badge, Button, Card } from "@/components/ui";
import { getLeadDisplayInfo, submitLeadEmail, type LeadResponse } from "@/lib/api";
import { buildMailmeteorLookupUrl } from "@/lib/linkedin";

export function NeedsInputLeadCard({
  runId,
  lead,
  onLeadUpdated,
}: {
  runId: string;
  lead: LeadResponse;
  onLeadUpdated: (updated: LeadResponse) => void;
}) {
  const info = getLeadDisplayInfo(lead);
  const [email, setEmail] = useState(lead.user_email || lead.email || "");
  const [name, setName] = useState(
    lead.user_name || (info.name !== lead.url ? lead.profile?.name || "" : ""),
  );
  const [company, setCompany] = useState(lead.user_company || info.company || "");
  const [title, setTitle] = useState(lead.user_title || info.title || "");
  const [notes, setNotes] = useState(lead.user_notes || lead.profile?.notes || "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const lookupUrl = lead.manual_lookup_url || buildMailmeteorLookupUrl(lead.url);
  const isNeedsDetails = lead.status === "needs_details";

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const updated = await submitLeadEmail(runId, lead.id, {
        email: email.trim() || null,
        name: name.trim() || null,
        company: company.trim() || null,
        title: title.trim() || null,
        notes: notes.trim() || null,
      });
      onLeadUpdated(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit details.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card className="p-4 sm:p-5 space-y-4 border-amber-200">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-slate-900 break-words">{info.name}</h3>
            <Badge tone="warning">
              {isNeedsDetails ? "Details needed" : "Email not found"}
            </Badge>
          </div>
          <a
            href={lead.url}
            target="_blank"
            rel="noopener noreferrer"
            className="block text-xs text-slate-500 hover:underline break-all"
          >
            {lead.url}
          </a>
          {lead.skip_reason && (
            <p className="text-xs text-amber-800 break-words">{lead.skip_reason}</p>
          )}
        </div>

        <a
          href={lookupUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex w-full min-h-[40px] shrink-0 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900 sm:w-auto sm:min-h-0"
        >
          Look up email ↗
        </a>
      </div>

      {error && <Alert tone="error">{error}</Alert>}

      {submitting && (
        <Alert tone="info">
          Building profile, selecting resume, and drafting personalized outreach...
        </Alert>
      )}

      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label
              htmlFor={`lead-email-${lead.id}`}
              className="block text-xs font-medium text-slate-700"
            >
              Email
            </label>
            <input
              id={`lead-email-${lead.id}`}
              type="text"
              inputMode="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@company.com"
              disabled={submitting}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-sm"
            />
          </div>

          <div>
            <label
              htmlFor={`lead-name-${lead.id}`}
              className="block text-xs font-medium text-slate-700"
            >
              Name
            </label>
            <input
              id={`lead-name-${lead.id}`}
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Jane Doe"
              disabled={submitting}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-sm"
            />
          </div>

          <div>
            <label
              htmlFor={`lead-company-${lead.id}`}
              className="block text-xs font-medium text-slate-700"
            >
              Company
            </label>
            <input
              id={`lead-company-${lead.id}`}
              type="text"
              value={company}
              onChange={(e) => setCompany(e.target.value)}
              placeholder="Acme Corp"
              disabled={submitting}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-sm"
            />
          </div>

          <div>
            <label
              htmlFor={`lead-title-${lead.id}`}
              className="block text-xs font-medium text-slate-700"
            >
              Title
            </label>
            <input
              id={`lead-title-${lead.id}`}
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="VP of Engineering"
              disabled={submitting}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-sm"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor={`lead-notes-${lead.id}`}
            className="block text-xs font-medium text-slate-700"
          >
            Notes (optional)
          </label>
          <textarea
            id={`lead-notes-${lead.id}`}
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Paste details from their LinkedIn profile (headline, team, recent projects)..."
            disabled={submitting}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-sm"
          />
        </div>

        <div className="flex justify-end">
          <Button type="submit" className="w-full sm:w-auto" disabled={submitting}>
            {submitting ? "Drafting..." : "Use these details"}
          </Button>
        </div>
      </form>
    </Card>
  );
}
