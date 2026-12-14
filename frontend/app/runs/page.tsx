// Runs history page listing all outreach runs and linking to run detail views.
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { Alert, Badge, Button, Card } from "@/components/ui";
import { listRuns } from "@/lib/api";

function statusTone(status: string): "success" | "warning" | "danger" | "info" | "neutral" {
  if (status === "completed") return "success";
  if (status === "awaiting_review") return "warning";
  if (status === "failed") return "danger";
  if (status === "running") return "info";
  return "neutral";
}

export default function RunsListPage() {
  const {
    data: runs,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["runs"],
    queryFn: listRuns,
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-slate-900">
            Outreach Runs
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Track active and completed outreach runs.
          </p>
        </div>
        <Link
          href="/runs/new"
          className="inline-flex min-h-[44px] sm:min-h-0 w-full sm:w-auto items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
        >
          New run
        </Link>
      </div>

      {isLoading && (
        <div className="space-y-3">
          {[1, 2, 3].map((item) => (
            <Card key={item} className="animate-pulse p-5">
              <div className="h-5 w-48 rounded bg-slate-200" />
              <div className="mt-2 h-4 w-64 rounded bg-slate-100" />
            </Card>
          ))}
        </div>
      )}

      {isError && (
        <Alert tone="error" title="Could not load runs">
          <p>{error instanceof Error ? error.message : "Unknown backend error."}</p>
          <Button variant="secondary" size="sm" className="mt-3" onClick={() => refetch()}>
            Retry
          </Button>
        </Alert>
      )}

      {!isLoading && !isError && runs && runs.length === 0 && (
        <Card className="p-10 text-center">
          <h2 className="text-base font-semibold text-slate-900">No runs yet</h2>
          <p className="mt-1 text-sm text-slate-600">
            Start a new outreach run to find emails and draft tailored messages.
          </p>
          <Link
            href="/runs/new"
            className="mt-4 inline-flex items-center rounded-lg bg-slate-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-slate-800"
          >
            Create first run
          </Link>
        </Card>
      )}

      {!isLoading && !isError && runs && runs.length > 0 && (
        <div className="space-y-3">
          {runs.map((run) => (
            <Card key={run.id} className="p-4 sm:p-5 transition-colors hover:border-slate-300">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/runs/${run.id}`}
                      className="text-base font-semibold text-slate-900 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900 rounded break-words"
                    >
                      {run.role}
                    </Link>
                    <Badge tone={statusTone(run.status)}>{run.status}</Badge>
                  </div>
                  <p className="text-xs text-slate-500">
                    Mode: {run.resume_mode} · Tone: {run.tone} · Created:{" "}
                    {new Date(run.created_at).toLocaleString()}
                  </p>
                </div>

                <Link
                  href={`/runs/${run.id}`}
                  className="inline-flex min-h-[40px] sm:min-h-0 w-full sm:w-auto items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 shrink-0"
                >
                  Open run
                </Link>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
