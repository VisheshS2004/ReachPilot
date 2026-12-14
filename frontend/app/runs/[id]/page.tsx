// Run detail page: SSE live progress, manual email/detail capture, human review, and results panel.
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";

import { CreditUsageBadge } from "@/components/credit-usage-badge";
import { NeedsInputLeadCard } from "@/components/needs-input-lead-card";
import {
  ReviewLeadCard,
  buildDefaultLeadEdits,
  type LeadDraftEdits,
  type ReviewActionState,
} from "@/components/review-lead-card";
import { Alert, Badge, Button, Card, Modal } from "@/components/ui";
import {
  getLeadDisplayInfo,
  getRun,
  getRunEventsUrl,
  getRuntimeConfig,
  listResumes,
  reviewRun,
  type LeadResponse,
  type ReviewDecisionPayload,
  type RunDetailResponse,
} from "@/lib/api";

type BadgeTone = "neutral" | "success" | "warning" | "danger" | "info";

function runStatusTone(status: string): BadgeTone {
  if (status === "completed") return "success";
  if (status === "awaiting_review") return "warning";
  if (status === "failed") return "danger";
  if (status === "running") return "info";
  return "neutral";
}

function getLeadStage(
  lead: LeadResponse,
  nodeName?: string,
): { label: string; tone: BadgeTone } {
  if (lead.status === "invalid_url" || lead.status === "failed" || lead.status === "send_failed") {
    return { label: "failed", tone: "danger" };
  }
  if (lead.status === "skipped") {
    return { label: "skipped", tone: "neutral" };
  }
  if (lead.status === "needs_email") {
    return { label: "email not found", tone: "warning" };
  }
  if (lead.status === "needs_details") {
    return { label: "details needed", tone: "warning" };
  }
  if (
    lead.status === "drafted" ||
    lead.status === "needs_attention" ||
    lead.status === "approved" ||
    lead.status === "draft_created" ||
    lead.status === "sent"
  ) {
    return { label: "ready", tone: "success" };
  }

  if (nodeName === "critique") return { label: "checking", tone: "info" };
  if (nodeName === "draft_email" || nodeName === "personalize") {
    return { label: "drafting", tone: "info" };
  }
  if (nodeName === "select_resume") return { label: "choosing resume", tone: "info" };
  if (nodeName === "build_profile" || nodeName === "email_gate" || lead.status === "profile_ready") {
    return { label: "building profile", tone: "info" };
  }
  return { label: "looking up email", tone: "info" };
}

function getOutcomeBadge(status: string): { label: string; tone: BadgeTone } {
  if (status === "draft_created") return { label: "Draft created", tone: "success" };
  if (status === "sent") return { label: "Sent", tone: "success" };
  if (status === "skipped") return { label: "Skipped", tone: "neutral" };
  return { label: "Failed", tone: "danger" };
}

function RunDetailContent() {
  const params = useParams<{ id: string }>();
  const runId = params.id;
  const queryClient = useQueryClient();

  const [leadNodes, setLeadNodes] = useState<Record<string, string>>({});
  const [sseState, setSseState] = useState<"idle" | "connecting" | "live" | "reconnecting">("idle");
  const [streamError, setStreamError] = useState<string | null>(null);

  const [editsByLead, setEditsByLead] = useState<Record<string, LeadDraftEdits>>({});
  const [decisionsByLead, setDecisionsByLead] = useState<Record<string, ReviewActionState>>({});
  const [sendImmediately, setSendImmediately] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [reviewSubmitting, setReviewSubmitting] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);

  const {
    data: run,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["run", runId],
    queryFn: () => getRun(runId),
    enabled: Boolean(runId),
  });

  const { data: resumes = [] } = useQuery({
    queryKey: ["resumes"],
    queryFn: listResumes,
  });

  const { data: runtimeConfig } = useQuery({
    queryKey: ["runtime-config"],
    queryFn: getRuntimeConfig,
    retry: false,
  });

  const allowSend = runtimeConfig?.allow_send === true;
  const runStatus = run?.status;
  const shouldStream = Boolean(runId && runStatus && runStatus !== "completed" && runStatus !== "failed");

  useEffect(() => {
    if (!shouldStream || !runId) return;

    let cancelled = false;
    let terminalReached = false;
    let es: EventSource | null = null;
    let reconnectTimer: number | null = null;

    const connect = () => {
      if (cancelled || terminalReached) return;
      setSseState((prev) => (prev === "idle" ? "connecting" : prev));
      const source = new EventSource(getRunEventsUrl(runId));
      es = source;

      source.onopen = () => {
        if (!cancelled) {
          setSseState("live");
        }
      };

      source.addEventListener("snapshot", (event) => {
        if (cancelled) return;
        try {
          const snapshot = JSON.parse((event as MessageEvent).data) as RunDetailResponse;
          queryClient.setQueryData(["run", runId], snapshot);
          setSseState("live");
        } catch {
          // Ignore malformed snapshot payload
        }
      });

      source.addEventListener("run_started", () => {
        if (!cancelled) {
          setSseState("live");
        }
      });

      source.addEventListener("lead_update", (event) => {
        if (cancelled) return;
        try {
          const payload = JSON.parse((event as MessageEvent).data) as {
            lead_id?: string;
            node?: string;
            status?: string;
          };
          if (payload.lead_id && payload.node) {
            const lid = payload.lead_id;
            const node = payload.node;
            setLeadNodes((prev) => ({ ...prev, [lid]: node }));
          }
          if (payload.lead_id && payload.status) {
            queryClient.setQueryData<RunDetailResponse | undefined>(["run", runId], (prev) => {
              if (!prev) return prev;
              return {
                ...prev,
                leads: prev.leads.map((item) =>
                  item.id === payload.lead_id ? { ...item, status: payload.status! } : item,
                ),
              };
            });
          }
        } catch {
          // Ignore malformed event payload
        }
        void queryClient.invalidateQueries({ queryKey: ["run", runId] });
        void queryClient.invalidateQueries({ queryKey: ["credit-usage"] });
      });

      source.addEventListener("awaiting_review", () => {
        if (cancelled) return;
        void queryClient.invalidateQueries({ queryKey: ["run", runId] });
        void queryClient.invalidateQueries({ queryKey: ["credit-usage"] });
      });

      source.addEventListener("run_completed", () => {
        if (cancelled) return;
        terminalReached = true;
        setSseState("idle");
        void queryClient.invalidateQueries({ queryKey: ["run", runId] });
        void queryClient.invalidateQueries({ queryKey: ["runs"] });
        void queryClient.invalidateQueries({ queryKey: ["credit-usage"] });
        source.close();
      });

      source.addEventListener("error", (event) => {
        if (cancelled) return;
        const msgEvent = event as MessageEvent;
        if (typeof msgEvent.data === "string" && msgEvent.data.trim()) {
          try {
            const payload = JSON.parse(msgEvent.data) as { detail?: string };
            if (payload.detail) {
              setStreamError(payload.detail);
              terminalReached = true;
              setSseState("idle");
              void queryClient.invalidateQueries({ queryKey: ["run", runId] });
              void queryClient.invalidateQueries({ queryKey: ["runs"] });
              source.close();
              return;
            }
          } catch {
            // Fall through to reconnect logic on network error
          }
        }

        if (source.readyState === EventSource.CLOSED && !terminalReached) {
          source.close();
          setSseState("reconnecting");
          reconnectTimer = window.setTimeout(connect, 2000);
        }
      });
    };

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      es?.close();
    };
  }, [runId, shouldStream, queryClient]);

  const handleLeadUpdated = (updatedLead: LeadResponse) => {
    queryClient.setQueryData<RunDetailResponse | undefined>(["run", runId], (prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        leads: prev.leads.map((item) => (item.id === updatedLead.id ? updatedLead : item)),
      };
    });
    setEditsByLead((prev) => ({
      ...prev,
      [updatedLead.id]: buildDefaultLeadEdits(updatedLead),
    }));
    void queryClient.invalidateQueries({ queryKey: ["run", runId] });
    void queryClient.invalidateQueries({ queryKey: ["credit-usage"] });
    void queryClient.invalidateQueries({ queryKey: ["runtime-config"] });
    void queryClient.invalidateQueries({ queryKey: ["runs"] });
  };

  const leads = useMemo(() => run?.leads ?? [], [run?.leads]);

  const needsInputLeads = useMemo(
    () => leads.filter((l) => l.status === "needs_email" || l.status === "needs_details"),
    [leads],
  );

  const reviewableLeads = useMemo(
    () => leads.filter((l) => l.status === "drafted" || l.status === "needs_attention"),
    [leads],
  );

  const outcomeLeads = useMemo(
    () =>
      leads.filter((l) =>
        ["draft_created", "sent", "skipped", "send_failed", "failed", "invalid_url"].includes(
          l.status,
        ),
      ),
    [leads],
  );

  const batchCounts = useMemo(() => {
    let approved = 0;
    let skipped = 0;
    let pending = 0;
    for (const lead of reviewableLeads) {
      const state = decisionsByLead[lead.id] ?? "pending";
      if (state === "approved") approved += 1;
      else if (state === "skipped") skipped += 1;
      else pending += 1;
    }
    return { approved, skipped, pending };
  }, [reviewableLeads, decisionsByLead]);

  const handleApproveAllReady = () => {
    setDecisionsByLead((prev) => {
      const next = { ...prev };
      for (const lead of reviewableLeads) {
        if (lead.email_status !== "risky") {
          next[lead.id] = "approved";
        }
      }
      return next;
    });
  };

  const handleSubmitReview = async () => {
    if (!run) return;
    setReviewSubmitting(true);
    setReviewError(null);

    const decisions: ReviewDecisionPayload[] = reviewableLeads.map((lead) => {
      const state = decisionsByLead[lead.id] ?? "pending";
      const currentEdits = editsByLead[lead.id] ?? buildDefaultLeadEdits(lead);
      if (state === "approved") {
        return {
          lead_id: lead.id,
          action: "approve",
          subject: currentEdits.subject,
          body: currentEdits.body,
          resume_id: currentEdits.resumeId || null,
          acknowledge_risky: currentEdits.acknowledgeRisky,
        };
      }
      return {
        lead_id: lead.id,
        action: "skip",
        acknowledge_risky: false,
      };
    });

    try {
      const updatedRun = await reviewRun(run.id, {
        decisions,
        send_mode: allowSend && sendImmediately ? "send" : "draft",
      });
      queryClient.setQueryData(["run", run.id], updatedRun);
      setConfirmOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.invalidateQueries({ queryKey: ["run", run.id] });
      void queryClient.invalidateQueries({ queryKey: ["runtime-config"] });
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "Failed to submit review decisions.");
      setConfirmOpen(false);
    } finally {
      setReviewSubmitting(false);
    }
  };

  if (isLoading) {
    return (
      <Card className="animate-pulse p-6 space-y-4">
        <div className="h-6 w-56 rounded bg-slate-200" />
        <div className="h-4 w-72 rounded bg-slate-100" />
        <div className="h-32 w-full rounded bg-slate-100" />
      </Card>
    );
  }

  if (isError || !run) {
    return (
      <Alert tone="error" title="Could not load run">
        <p>{error instanceof Error ? error.message : "Run not found."}</p>
        <div className="mt-3 flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => refetch()}>
            Retry
          </Button>
          <Link
            href="/runs"
            className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
          >
            Back to runs
          </Link>
        </div>
      </Alert>
    );
  }

  const anyDraftCreated = outcomeLeads.some((l) => l.status === "draft_created");
  const anySent = outcomeLeads.some((l) => l.status === "sent");
  const effectiveSendMode = allowSend && sendImmediately;

  return (
    <div className="space-y-6">
      {/* Run header + credit widget */}
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-slate-900 break-words">
              {run.role}
            </h1>
            <Badge tone={runStatusTone(run.status)}>{run.status}</Badge>
            {shouldStream && (
              <Badge tone={sseState === "live" ? "info" : "neutral"}>
                {sseState === "live"
                  ? "Live updates"
                  : sseState === "reconnecting"
                    ? "Reconnecting..."
                    : "Connecting..."}
              </Badge>
            )}
          </div>
          <p className="text-xs text-slate-500 break-words">
            Run ID: <span className="font-mono break-all">{run.id}</span> · Tone: {run.tone} ·
            Resume mode: {run.resume_mode} · Created: {new Date(run.created_at).toLocaleString()}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <CreditUsageBadge />
          <Link
            href="/runs"
            className="inline-flex min-h-[38px] items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 sm:min-h-0"
          >
            All runs
          </Link>
        </div>
      </div>

      {streamError && (
        <Alert tone="error" title="Run execution error">
          {streamError}
        </Alert>
      )}

      {reviewError && (
        <Alert tone="error" title="Review submission failed">
          {reviewError}
        </Alert>
      )}

      {/* Task 1: Progress list (single-DOM responsive cards on mobile, table grid on desktop) */}
      <Card className="overflow-hidden">
        <div className="border-b border-slate-200 px-4 py-3 sm:px-5 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Lead progress ({leads.length})</h2>
          {run.status === "running" && (
            <span className="text-xs text-slate-500">Processing leads in parallel...</span>
          )}
        </div>
        {leads.length === 0 ? (
          <div className="p-6 text-sm text-slate-500">Initializing leads...</div>
        ) : (
          <div>
            <div className="hidden md:grid md:grid-cols-12 md:gap-4 border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-medium text-slate-600">
              <div className="col-span-3">Recipient</div>
              <div className="col-span-2">Company</div>
              <div className="col-span-3">Email</div>
              <div className="col-span-2">Stage</div>
              <div className="col-span-2">Details / Reason</div>
            </div>
            <ul className="divide-y divide-slate-200 bg-white">
              {leads.map((lead) => {
                const info = getLeadDisplayInfo(lead);
                const stage = getLeadStage(lead, leadNodes[lead.id]);
                const reasonText = lead.error || lead.skip_reason || "";
                return (
                  <li
                    key={lead.id}
                    className="grid grid-cols-1 gap-x-4 gap-y-1.5 px-4 py-3.5 text-sm md:grid-cols-12 md:items-start"
                  >
                    <div className="flex items-start justify-between gap-2 md:contents">
                      <div className="min-w-0 font-medium text-slate-900 md:col-span-3 md:order-1">
                        <div className="break-words">{info.name}</div>
                        {info.title && (
                          <div className="text-xs font-normal text-slate-500 break-words">
                            {info.title}
                          </div>
                        )}
                      </div>
                      <div className="shrink-0 md:col-span-2 md:order-4">
                        <Badge tone={stage.tone}>{stage.label}</Badge>
                      </div>
                    </div>

                    <div className="min-w-0 text-slate-700 md:col-span-2 md:order-2">
                      <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400 md:hidden">
                        Company:{" "}
                      </span>
                      <span className="break-words">{info.company || "—"}</span>
                    </div>

                    <div className="min-w-0 font-mono text-xs text-slate-700 md:col-span-3 md:order-3">
                      <span className="font-sans text-[11px] font-medium uppercase tracking-wide text-slate-400 md:hidden">
                        Email:{" "}
                      </span>
                      <span className="break-all">{lead.email || "—"}</span>
                    </div>

                    <div className="min-w-0 text-xs text-slate-600 md:col-span-2 md:order-5">
                      {reasonText ? (
                        <span className="break-words">{reasonText}</span>
                      ) : (
                        <span className="hidden md:inline">—</span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </Card>

      {/* Task 2: Leads needing manual email or profile details */}
      {needsInputLeads.length > 0 && (
        <section aria-label="Leads needing input" className="space-y-3">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">
              Needs email or details ({needsInputLeads.length})
            </h2>
            <p className="text-xs text-slate-600">
              Look up or paste the missing email and profile details to draft outreach for these
              leads.
            </p>
          </div>
          <div className="space-y-4">
            {needsInputLeads.map((lead) => (
              <NeedsInputLeadCard
                key={`${lead.id}:${lead.updated_at}`}
                runId={run.id}
                lead={lead}
                onLeadUpdated={handleLeadUpdated}
              />
            ))}
          </div>
        </section>
      )}

      {/* Task 3: Review UI when run is awaiting review */}
      {run.status === "awaiting_review" && reviewableLeads.length > 0 && (
        <section aria-label="Human review" className="space-y-4">
          <Card className="p-4 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between bg-slate-50/70">
            <div className="space-y-1">
              <h2 className="text-lg font-semibold text-slate-900">Review outreach drafts</h2>
              <p className="text-xs text-slate-600">
                Approved: <span className="font-semibold text-emerald-700">{batchCounts.approved}</span>{" "}
                · Skipped: <span className="font-semibold text-slate-700">{batchCounts.skipped}</span>{" "}
                · Pending: <span className="font-semibold text-slate-700">{batchCounts.pending}</span>
              </p>
            </div>

            <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:gap-3">
              {allowSend && (
                <label className="inline-flex min-h-[40px] items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 cursor-pointer sm:min-h-0">
                  <input
                    type="checkbox"
                    checked={sendImmediately}
                    onChange={(e) => setSendImmediately(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-400 text-slate-900 focus:ring-slate-900"
                  />
                  <span>Send immediately (instead of saving drafts)</span>
                </label>
              )}

              <Button
                variant="secondary"
                size="sm"
                className="w-full sm:w-auto"
                onClick={handleApproveAllReady}
              >
                Approve all ready
              </Button>

              <Button
                variant="primary"
                size="sm"
                className="w-full sm:w-auto"
                onClick={() => setConfirmOpen(true)}
                disabled={
                  reviewSubmitting || (batchCounts.approved === 0 && batchCounts.pending > 0)
                }
              >
                {effectiveSendMode
                  ? `Send emails for ${batchCounts.approved} approved`
                  : `Create Gmail drafts for ${batchCounts.approved} approved`}
              </Button>
            </div>
          </Card>

          <div className="space-y-4">
            {reviewableLeads.map((lead) => (
              <ReviewLeadCard
                key={`${lead.id}:${lead.updated_at}`}
                runId={run.id}
                lead={lead}
                resumes={resumes}
                mode="batch"
                decision={decisionsByLead[lead.id] ?? "pending"}
                edits={editsByLead[lead.id] ?? buildDefaultLeadEdits(lead)}
                allowSend={allowSend}
                sendImmediately={sendImmediately}
                onEditsChange={(leadId, next) =>
                  setEditsByLead((prev) => ({ ...prev, [leadId]: next }))
                }
                onDecisionChange={(leadId, action, edits) => {
                  setEditsByLead((prev) => ({ ...prev, [leadId]: edits }));
                  setDecisionsByLead((prev) => ({ ...prev, [leadId]: action }));
                }}
                onLeadUpdated={handleLeadUpdated}
              />
            ))}
          </div>
        </section>
      )}

      {/* Task 4: Late leads added after run completed */}
      {run.status === "completed" && reviewableLeads.length > 0 && (
        <section aria-label="Late leads ready for approval" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">
                Late leads ready for approval ({reviewableLeads.length})
              </h2>
              <p className="text-xs text-slate-600">
                These leads were completed after the main run finished and are approved one at a
                time.
              </p>
            </div>
            {allowSend && (
              <label className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={sendImmediately}
                  onChange={(e) => setSendImmediately(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-400 text-slate-900 focus:ring-slate-900"
                />
                <span>Send immediately</span>
              </label>
            )}
          </div>

          <div className="space-y-4">
            {reviewableLeads.map((lead) => (
              <ReviewLeadCard
                key={`${lead.id}:${lead.updated_at}`}
                runId={run.id}
                lead={lead}
                resumes={resumes}
                mode="late"
                edits={editsByLead[lead.id] ?? buildDefaultLeadEdits(lead)}
                allowSend={allowSend}
                sendImmediately={sendImmediately}
                onEditsChange={(leadId, next) =>
                  setEditsByLead((prev) => ({ ...prev, [leadId]: next }))
                }
                onLeadUpdated={handleLeadUpdated}
              />
            ))}
          </div>
        </section>
      )}

      {/* Task 5: Results panel after completion / finalized lead outcomes */}
      {(run.status === "completed" || outcomeLeads.length > 0) && (
        <section aria-label="Run results" className="space-y-3">
          <h2 className="text-lg font-semibold text-slate-900">Results</h2>

          {anyDraftCreated && (
            <Alert tone="success" title="Gmail Drafts ready">
              Open Gmail Drafts (or check <code className="font-mono">backend/outbox/</code> in
              mock dev mode) to inspect and send your created email drafts.
            </Alert>
          )}

          {anySent && (
            <Alert tone="info" title="Emails sent">
              Approved emails marked as sent were dispatched via Mail MCP.
            </Alert>
          )}

          {outcomeLeads.length === 0 ? (
            <Card className="p-6 text-sm text-slate-600">
              No finalized leads yet.
            </Card>
          ) : (
            <Card className="overflow-hidden">
              <div className="hidden md:grid md:grid-cols-12 md:gap-4 border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-medium text-slate-600">
                <div className="col-span-3">Recipient</div>
                <div className="col-span-3">Email</div>
                <div className="col-span-2">Outcome</div>
                <div className="col-span-4">Details</div>
              </div>
              <ul className="divide-y divide-slate-200 bg-white">
                {outcomeLeads.map((lead) => {
                  const info = getLeadDisplayInfo(lead);
                  const badge = getOutcomeBadge(lead.status);
                  const detailText =
                    lead.status === "draft_created" && lead.mail_draft_id
                      ? `Draft ID: ${lead.mail_draft_id}`
                      : lead.status === "sent" && lead.sent_at
                        ? `Sent at ${new Date(lead.sent_at).toLocaleString()}`
                        : lead.error || lead.skip_reason || "—";
                  return (
                    <li
                      key={lead.id}
                      className="grid grid-cols-1 gap-x-4 gap-y-1.5 px-4 py-3.5 text-sm md:grid-cols-12 md:items-start"
                    >
                      <div className="flex items-start justify-between gap-2 md:contents">
                        <div className="min-w-0 font-medium text-slate-900 break-words md:col-span-3 md:order-1">
                          {info.name}
                          {info.company ? (
                            <span className="ml-1 font-normal text-slate-500">
                              ({info.company})
                            </span>
                          ) : null}
                        </div>
                        <div className="shrink-0 md:col-span-2 md:order-3">
                          <Badge tone={badge.tone}>{badge.label}</Badge>
                        </div>
                      </div>

                      <div className="min-w-0 font-mono text-xs text-slate-700 md:col-span-3 md:order-2">
                        <span className="font-sans text-[11px] font-medium uppercase tracking-wide text-slate-400 md:hidden">
                          Email:{" "}
                        </span>
                        <span className="break-all">{lead.email || "—"}</span>
                      </div>

                      <div className="min-w-0 text-xs text-slate-600 md:col-span-4 md:order-4 break-words">
                        {detailText}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </Card>
          )}
        </section>
      )}

      {/* Confirmation dialog for POST /runs/{id}/review */}
      <Modal
        open={confirmOpen}
        onClose={() => !reviewSubmitting && setConfirmOpen(false)}
        title={
          effectiveSendMode ? "Confirm sending outreach emails" : "Confirm creating Gmail drafts"
        }
      >
        <div className="space-y-4">
          {effectiveSendMode ? (
            <Alert tone="warning" title="Sending live emails">
              This will immediately <strong>send real emails</strong> to {batchCounts.approved}{" "}
              approved lead(s) via Mail MCP, and skip {batchCounts.skipped + batchCounts.pending}{" "}
              remaining reviewable lead(s). Sent emails cannot be unsent.
            </Alert>
          ) : (
            <p className="text-sm text-slate-700">
              This will create <strong>Gmail drafts</strong> (no emails will be sent automatically)
              for <strong>{batchCounts.approved}</strong> approved lead(s) and skip{" "}
              <strong>{batchCounts.skipped + batchCounts.pending}</strong> remaining reviewable
              lead(s).
            </p>
          )}

          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              variant="secondary"
              className="w-full sm:w-auto"
              onClick={() => setConfirmOpen(false)}
              disabled={reviewSubmitting}
            >
              Cancel
            </Button>
            <Button
              variant={effectiveSendMode ? "danger" : "primary"}
              className="w-full sm:w-auto"
              onClick={handleSubmitReview}
              disabled={reviewSubmitting}
            >
              {reviewSubmitting
                ? "Submitting..."
                : effectiveSendMode
                  ? `Send ${batchCounts.approved} email(s)`
                  : `Create ${batchCounts.approved} draft(s)`}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

export default function RunDetailPage() {
  return (
    <Suspense
      fallback={
        <Card className="animate-pulse p-6 space-y-3">
          <div className="h-6 w-56 rounded bg-slate-200" />
          <div className="h-4 w-72 rounded bg-slate-100" />
        </Card>
      }
    >
      <RunDetailContent />
    </Suspense>
  );
}
