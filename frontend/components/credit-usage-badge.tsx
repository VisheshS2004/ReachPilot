// Reusable provider credit (>80% warning) and daily email quota pills.
"use client";

import { useQuery } from "@tanstack/react-query";

import { getRuntimeConfig, getUsage, type CreditUsageItem } from "@/lib/api";

export function formatCredits(items: CreditUsageItem[]): string | null {
  const capped = items.filter(
    (item) => item.limit !== null && item.remaining !== null && item.limit > 0,
  );
  if (capped.length === 0) return null;
  const parts = capped.map((item) => {
    const name = item.provider.charAt(0).toUpperCase() + item.provider.slice(1);
    return `${name} ${item.remaining}/${item.limit}`;
  });
  return `${parts.join(" · ")} remaining`;
}

export function hasHighCreditUsage(items: CreditUsageItem[]): CreditUsageItem[] {
  return items.filter(
    (item) =>
      Boolean(item.warning) ||
      (item.limit !== null && item.limit > 0 && item.used / item.limit > 0.8),
  );
}

export function CreditUsageBadge({ className = "" }: { className?: string }) {
  const { data: usage, isError } = useQuery({
    queryKey: ["credit-usage"],
    queryFn: getUsage,
    staleTime: 60_000,
    retry: false,
  });

  const { data: config } = useQuery({
    queryKey: ["runtime-config"],
    queryFn: getRuntimeConfig,
    staleTime: 30_000,
    retry: false,
  });

  const creditText = !isError && usage ? formatCredits(usage) : null;
  const highUsage = !isError && usage ? hasHighCreditUsage(usage) : [];
  const hasDaily =
    typeof config?.emails_remaining_today === "number" &&
    typeof config?.max_emails_per_day === "number";

  if (!creditText && !hasDaily) return null;

  return (
    <div className={`flex flex-wrap items-center gap-2 ${className}`}>
      {creditText && (
        <div
          aria-label="Email provider credits"
          title={highUsage.map((h) => h.warning || `${h.provider} >80% used`).join(" ")}
          className={`rounded-full border px-3 py-1 text-xs font-medium ${
            highUsage.length > 0
              ? "border-amber-300 bg-amber-50 text-amber-900"
              : "border-slate-200 bg-slate-50 text-slate-700"
          }`}
        >
          {creditText}
          {highUsage.length > 0 && (
            <span className="ml-1.5 font-semibold text-amber-800">
              (&gt;80% used)
            </span>
          )}
        </div>
      )}

      {hasDaily && (
        <div
          aria-label="Daily email quota remaining"
          className={`rounded-full border px-3 py-1 text-xs font-medium ${
            (config.emails_remaining_today ?? 0) === 0
              ? "border-rose-300 bg-rose-50 text-rose-800"
              : "border-slate-200 bg-slate-50 text-slate-700"
          }`}
        >
          Daily quota: {config.emails_remaining_today}/{config.max_emails_per_day} left
        </div>
      )}
    </div>
  );
}
