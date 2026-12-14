// Review card component supporting draft editing, resume override, risky gating, batch review, and late approval.
"use client";

import { useState } from "react";

import { Alert, Badge, Button, Card } from "@/components/ui";
import {
  approveLateLead,
  getLeadDisplayInfo,
  regenerateLead,
  type LeadResponse,
  type ResumeListItem,
} from "@/lib/api";

export type ReviewActionState = "pending" | "approved" | "skipped";

export interface LeadDraftEdits {
  subject: string;
  body: string;
  resumeId: string;
  acknowledgeRisky: boolean;
}

export function buildDefaultLeadEdits(lead: LeadResponse): LeadDraftEdits {
  return {
    subject: lead.subject ?? "",
    body: lead.body ?? "",
    resumeId: lead.selected_resume_id ?? "",
    acknowledgeRisky: false,
  };
}

function countWords(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

function formatConfidence(value: number | null): string | null {
  if (value === null || Number.isNaN(value)) return null;
  const pct = value <= 1 ? Math.round(value * 100) : Math.round(value);
  return `${pct}% confidence`;
}

function EmailStatusBadge({ status }: { status: string | null }) {
  if (status === "verified") {
    return <Badge tone="success">Verified</Badge>;
  }
  if (status === "user_provided") {
    return <Badge tone="info">User-provided</Badge>;
  }
  if (status === "risky") {
    return <Badge tone="warning">Risky</Badge>;
  }
  return <Badge tone="neutral">{status ?? "Unknown"}</Badge>;
}

export interface ReviewLeadCardProps {
  runId: string;
  lead: LeadResponse;
  resumes: ResumeListItem[];
  mode: "batch" | "late";
  decision?: ReviewActionState;
  edits?: LeadDraftEdits;
  allowSend?: boolean;
  sendImmediately?: boolean;
  onEditsChange?: (leadId: string, next: LeadDraftEdits) => void;
  onDecisionChange?: (leadId: string, action: ReviewActionState, edits: LeadDraftEdits) => void;
  onLeadUpdated: (lead: LeadResponse) => void;
}

export function ReviewLeadCard({
  runId,
  lead,
  resumes,
  mode,
  decision = "pending",
  edits,
  allowSend = false,
  sendImmediately = false,
  onEditsChange,
  onDecisionChange,
  onLeadUpdated,
}: ReviewLeadCardProps) {
  const [localEdits, setLocalEdits] = useState<LeadDraftEdits>(() => buildDefaultLeadEdits(lead));
  const [instruction, setInstruction] = useState("");
  const [regenerating, setRegenerating] = useState(false);
  const [approvingLate, setApprovingLate] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const current = edits ?? localEdits;
  const info = getLeadDisplayInfo(lead);
  const isRisky = lead.email_status === "risky";
  const subjectLen = current.subject.length;
  const bodyWords = countWords(current.body);
  const chosenResume = resumes.find((r) => r.id === (lead.selected_resume_id || current.resumeId));
  const confidenceText = formatConfidence(lead.resume_confidence);
  const hooks = Array.isArray(lead.hooks) ? lead.hooks.filter((h) => h && h.hook) : [];
  const critiqueWarnings = Array.isArray(lead.critique_notes) ? lead.critique_notes : [];
  const busy = regenerating || approvingLate;

  const updateEdits = (patch: Partial<LeadDraftEdits>) => {
    const next: LeadDraftEdits = { ...current, ...patch };
    setLocalEdits(next);
    onEditsChange?.(lead.id, next);
  };

  const runRegenerate = async (overrideResumeId?: string) => {
    setRegenerating(true);
    setError(null);
    try {
      const updated = await regenerateLead(runId, lead.id, {
        instruction: instruction.trim() || null,
        resume_id: overrideResumeId || null,
      });
      const refreshed: LeadDraftEdits = {
        ...current,
        subject: updated.subject ?? "",
        body: updated.body ?? "",
        resumeId: updated.selected_resume_id ?? current.resumeId,
      };
      setLocalEdits(refreshed);
      onEditsChange?.(lead.id, refreshed);
      if (mode === "batch") {
        onDecisionChange?.(lead.id, "pending", refreshed);
      }
      onLeadUpdated(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate draft.");
    } finally {
      setRegenerating(false);
    }
  };

  const handleApprove = async () => {
    if (isRisky && !current.acknowledgeRisky) return;

    if (mode === "batch") {
      onDecisionChange?.(lead.id, "approved", current);
      return;
    }

    setApprovingLate(true);
    setError(null);
    try {
      const updated = await approveLateLead(runId, lead.id, {
        subject: current.subject,
        body: current.body,
        resume_id: current.resumeId || null,
        acknowledge_risky: current.acknowledgeRisky,
        send_mode: allowSend && sendImmediately ? "send" : undefined,
      });
      onLeadUpdated(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to approve lead.");
    } finally {
      setApprovingLate(false);
    }
  };

  const handleSkip = () => {
    onDecisionChange?.(lead.id, "skipped", current);
  };

  const approveDisabled = busy || (isRisky && !current.acknowledgeRisky);

  return (
    <Card
      className={`p-5 space-y-4 ${
        mode === "batch" && decision === "approved"
          ? "border-emerald-300 ring-1 ring-emerald-200"
          : mode === "batch" && decision === "skipped"
            ? "border-slate-300 bg-slate-50/70 opacity-85"
            : ""
      }`}
    >
      {/* Header: recipient + email badge + state */}
      <div className="flex flex-wrap items-start justify-between gap-2 sm:gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-slate-900 break-words">{info.name}</h3>
            {mode === "batch" && decision === "approved" && <Badge tone="success">Approved</Badge>}
            {mode === "batch" && decision === "skipped" && <Badge tone="neutral">Skipped</Badge>}
            {lead.status === "needs_attention" && (
              <Badge tone="warning">Needs attention</Badge>
            )}
            {mode === "late" && <Badge tone="info">Late lead</Badge>}
          </div>

          {(info.title || info.company) && (
            <p className="text-sm text-slate-600 break-words">
              {[info.title, info.company].filter(Boolean).join(" · ")}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2 pt-0.5">
            {lead.email && (
              <span className="font-mono text-xs font-medium text-slate-800 break-all">
                {lead.email}
              </span>
            )}
            <EmailStatusBadge status={lead.email_status} />
            {lead.email_provider && (
              <span className="text-xs text-slate-500">via {lead.email_provider}</span>
            )}
          </div>
        </div>

        <a
          href={lead.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-[36px] items-center rounded-md px-2 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900 hover:underline sm:min-h-0 sm:px-0"
        >
          LinkedIn ↗
        </a>
      </div>

      {error && <Alert tone="error">{error}</Alert>}

      {/* Critique warnings when status is needs_attention */}
      {lead.status === "needs_attention" && (
        <Alert tone="warning" title="Critique warnings">
          {critiqueWarnings.length > 0 ? (
            <ul className="mt-1 list-disc pl-4 space-y-0.5">
              {critiqueWarnings.map((note, idx) => (
                <li key={idx}>{note}</li>
              ))}
            </ul>
          ) : (
            <p className="mt-1">Please review this draft carefully before approving.</p>
          )}
        </Alert>
      )}

      {/* Personalization hooks used (shown only when present) */}
      {hooks.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1.5">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-600">
            Hooks used
          </div>
          <ul className="space-y-1 text-xs text-slate-700 list-disc pl-4">
            {hooks.map((item, idx) => (
              <li key={idx}>
                <span className="font-medium text-slate-900">{item.hook}</span>
                {item.evidence ? (
                  <span className="text-slate-500"> — &ldquo;{item.evidence}&rdquo;</span>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Resume choice + override */}
      <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs text-slate-700">
            <span className="font-semibold text-slate-900">Chosen resume:</span>{" "}
            {chosenResume ? `${chosenResume.label} (${chosenResume.filename})` : "None"}
            {confidenceText && <span className="ml-2 text-slate-500">({confidenceText})</span>}
          </div>
        </div>

        {lead.resume_reason && (
          <p className="text-xs text-slate-600">{lead.resume_reason}</p>
        )}

        <div className="flex flex-col gap-2 pt-1 sm:flex-row sm:items-center">
          <label htmlFor={`resume-select-${lead.id}`} className="sr-only">
            Override resume
          </label>
          <select
            id={`resume-select-${lead.id}`}
            aria-label="Override resume"
            value={current.resumeId}
            onChange={(e) => updateEdits({ resumeId: e.target.value })}
            disabled={busy}
            className="w-full min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-xs"
          >
            {resumes.length === 0 && <option value="">No resumes available</option>}
            {resumes.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label} ({r.filename})
              </option>
            ))}
          </select>
          <Button
            variant="secondary"
            size="sm"
            className="w-full sm:w-auto"
            onClick={() => runRegenerate(current.resumeId || undefined)}
            disabled={busy || !current.resumeId}
          >
            {regenerating ? "Re-drafting..." : "Re-draft with this resume"}
          </Button>
        </div>
      </div>

      {/* Editable Subject & Body */}
      <div className="space-y-3">
        <div>
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor={`subject-${lead.id}`}
              className="block text-xs font-medium text-slate-700"
            >
              Subject
            </label>
            <span
              className={`text-xs ${
                subjectLen > 60 ? "font-medium text-amber-700" : "text-slate-500"
              }`}
            >
              {subjectLen} chars{subjectLen > 60 ? " (over 60-char limit)" : ""}
            </span>
          </div>
          <input
            id={`subject-${lead.id}`}
            type="text"
            value={current.subject}
            onChange={(e) => updateEdits({ subject: e.target.value })}
            disabled={busy}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:text-sm"
          />
        </div>

        <div>
          <div className="flex items-center justify-between gap-2">
            <label
              htmlFor={`body-${lead.id}`}
              className="block text-xs font-medium text-slate-700"
            >
              Email body
            </label>
            <span
              className={`text-xs ${
                bodyWords > 120 ? "font-medium text-amber-700" : "text-slate-500"
              }`}
            >
              {bodyWords} words{bodyWords > 120 ? " (over 120-word target)" : ""}
            </span>
          </div>
          <textarea
            id={`body-${lead.id}`}
            rows={7}
            value={current.body}
            onChange={(e) => updateEdits({ body: e.target.value })}
            disabled={busy}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white p-3 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:text-sm"
          />
        </div>
      </div>

      {/* Regenerate instruction row */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <label htmlFor={`instruction-${lead.id}`} className="sr-only">
          Regenerate instruction
        </label>
        <input
          id={`instruction-${lead.id}`}
          type="text"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="Optional instruction (e.g. shorten opening, mention Go experience)..."
          disabled={busy}
          className="w-full min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900 disabled:bg-slate-100 sm:py-1.5 sm:text-xs"
        />
        <Button
          variant="secondary"
          size="sm"
          className="w-full sm:w-auto"
          onClick={() =>
            runRegenerate(
              current.resumeId && current.resumeId !== lead.selected_resume_id
                ? current.resumeId
                : undefined,
            )
          }
          disabled={busy}
        >
          {regenerating ? "Regenerating..." : "Regenerate"}
        </Button>
      </div>

      {/* Risky email acknowledgement + Approve / Skip buttons */}
      <div className="flex flex-col gap-3 border-t border-slate-100 pt-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <div>
          {isRisky && (
            <label className="inline-flex min-h-[36px] items-center gap-2 text-xs font-medium text-amber-900 cursor-pointer sm:min-h-0">
              <input
                type="checkbox"
                checked={current.acknowledgeRisky}
                onChange={(e) => updateEdits({ acknowledgeRisky: e.target.checked })}
                disabled={busy}
                className="h-4 w-4 rounded border-amber-400 text-slate-900 focus:ring-slate-900"
              />
              <span>I understand this email may bounce</span>
            </label>
          )}
        </div>

        <div className="flex w-full flex-col-reverse gap-2 sm:w-auto sm:flex-row sm:items-center">
          {mode === "batch" && (
            <Button
              variant={decision === "skipped" ? "secondary" : "ghost"}
              size="sm"
              className="w-full sm:w-auto"
              onClick={handleSkip}
              disabled={busy}
            >
              {decision === "skipped" ? "Skipped" : "Skip"}
            </Button>
          )}
          <Button
            variant="primary"
            size="sm"
            className="w-full sm:w-auto"
            onClick={handleApprove}
            disabled={approveDisabled}
          >
            {approvingLate
              ? allowSend && sendImmediately
                ? "Sending..."
                : "Creating draft..."
              : mode === "late"
                ? allowSend && sendImmediately
                  ? "Approve & send"
                  : "Approve & create draft"
                : decision === "approved"
                  ? "Approved"
                  : "Approve"}
          </Button>
        </div>
      </div>
    </Card>
  );
}
