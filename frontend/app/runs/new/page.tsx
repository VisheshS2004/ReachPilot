// New Run page: lead table (up to 20 rows), bulk URL paste, Mailmeteor lookup link, and run settings.
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { useFieldArray, useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Alert, Badge, Button, Card, Modal } from "@/components/ui";
import { createRun, listResumes, type ResumeMode, type ToneOption } from "@/lib/api";
import { buildMailmeteorLookupUrl, validateAndNormalizeLinkedInUrl } from "@/lib/linkedin";

const MAX_LEADS = 20;

const leadRowSchema = z.object({
  url: z
    .string()
    .trim()
    .refine((val) => validateAndNormalizeLinkedInUrl(val).ok, {
      message: "Must be a valid linkedin.com/in/<profile> URL.",
    }),
  name: z.string().optional(),
  company: z.string().optional(),
  title: z.string().optional(),
  email: z
    .string()
    .optional()
    .refine((val) => !val || !val.trim() || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val.trim()), {
      message: "Invalid email syntax.",
    }),
  notes: z.string().optional(),
});

const newRunFormSchema = z
  .object({
    role: z.string().trim().min(1, "Target role is required.").max(200),
    job_description: z.string().optional(),
    tone: z.enum(["formal", "friendly", "concise"]),
    resume_mode: z.enum(["auto", "pinned"]),
    pinned_resume_id: z.string().optional(),
    leads: z.array(leadRowSchema).min(1, "Add at least one lead.").max(MAX_LEADS),
  })
  .refine(
    (data) => data.resume_mode !== "pinned" || Boolean(data.pinned_resume_id),
    {
      message: "Select a resume when using a single pinned resume.",
      path: ["pinned_resume_id"],
    },
  );

interface FormValues {
  role: string;
  job_description: string;
  tone: ToneOption;
  resume_mode: ResumeMode;
  pinned_resume_id: string;
  leads: Array<{
    url: string;
    name: string;
    company: string;
    title: string;
    email: string;
    notes: string;
  }>;
}

const EMPTY_LEAD = {
  url: "",
  name: "",
  company: "",
  title: "",
  email: "",
  notes: "",
};

function NewRunContent() {
  const router = useRouter();
  const [pasteOpen, setPasteOpen] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [pasteNotice, setPasteNotice] = useState<string | null>(null);
  const [expandedNotes, setExpandedNotes] = useState<Record<number, boolean>>({});
  const [submitError, setSubmitError] = useState<string | null>(null);

  const {
    data: resumes,
    isLoading: resumesLoading,
    isError: resumesError,
    error: resumesErrorObj,
  } = useQuery({
    queryKey: ["resumes"],
    queryFn: listResumes,
  });

  const {
    register,
    control,
    handleSubmit,
    setError,
    clearErrors,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    defaultValues: {
      role: "",
      job_description: "",
      tone: "formal",
      resume_mode: "auto",
      pinned_resume_id: "",
      leads: [{ ...EMPTY_LEAD }],
    },
  });

  const { fields, append, remove, replace } = useFieldArray({
    control,
    name: "leads",
  });

  const watchedLeads = useWatch({ control, name: "leads" });
  const resumeMode = useWatch({ control, name: "resume_mode" }) ?? "auto";

  const duplicateRows = useMemo(() => {
    const counts = new Map<string, number>();
    const rowNorms = new Map<number, string>();
    (watchedLeads ?? []).forEach((row, index) => {
      const check = validateAndNormalizeLinkedInUrl(row?.url ?? "");
      if (check.ok) {
        rowNorms.set(index, check.normalized);
        counts.set(check.normalized, (counts.get(check.normalized) ?? 0) + 1);
      }
    });
    const dupes = new Set<number>();
    rowNorms.forEach((norm, index) => {
      if ((counts.get(norm) ?? 0) > 1) {
        dupes.add(index);
      }
    });
    return dupes;
  }, [watchedLeads]);

  const handleBulkPaste = () => {
    const lines = pasteText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);

    if (lines.length === 0) {
      setPasteOpen(false);
      return;
    }

    const existingNonEmpty = watchedLeads.filter(
      (r) => r.url.trim() || r.name.trim() || r.email.trim(),
    );
    const available = MAX_LEADS - existingNonEmpty.length;
    const slice = lines.slice(0, Math.max(0, available));
    const merged = [
      ...existingNonEmpty,
      ...slice.map((url) => ({ ...EMPTY_LEAD, url })),
    ];

    replace(merged.length > 0 ? merged : [{ ...EMPTY_LEAD }]);
    if (lines.length > available) {
      setPasteNotice(
        `Added ${slice.length} URL(s); capped at ${MAX_LEADS} leads maximum per run.`,
      );
    } else {
      setPasteNotice(null);
    }
    setPasteText("");
    setPasteOpen(false);
  };

  const onSubmit = async (values: FormValues) => {
    setSubmitError(null);
    clearErrors();

    const parsed = newRunFormSchema.safeParse(values);
    if (!parsed.success) {
      for (const issue of parsed.error.issues) {
        if (issue.path[0] === "leads" && typeof issue.path[1] === "number") {
          const field = issue.path[2] as keyof FormValues["leads"][number] | undefined;
          if (field) {
            setError(`leads.${issue.path[1]}.${field}`, { message: issue.message });
          }
        } else if (issue.path[0]) {
          setError(issue.path[0] as keyof FormValues, { message: issue.message });
        }
      }
      return;
    }

    try {
      const created = await createRun({
        role: parsed.data.role,
        job_description: parsed.data.job_description?.trim() || null,
        tone: parsed.data.tone,
        resume_mode: parsed.data.resume_mode,
        pinned_resume_id:
          parsed.data.resume_mode === "pinned" ? parsed.data.pinned_resume_id || null : null,
        send_mode: "draft",
        leads: parsed.data.leads.map((row) => ({
          url: row.url.trim(),
          name: row.name?.trim() || null,
          company: row.company?.trim() || null,
          title: row.title?.trim() || null,
          email: row.email?.trim() || null,
          notes: row.notes?.trim() || null,
        })),
      });
      router.push(`/runs/${created.run_id}`);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Failed to start outreach run.");
    }
  };

  const noResumes = !resumesLoading && !resumesError && (resumes?.length ?? 0) === 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">New Outreach Run</h1>
        <p className="mt-1 text-sm text-slate-600">
          Add up to {MAX_LEADS} LinkedIn profiles, choose your target role and tone, and generate
          reviewable drafts.
        </p>
      </div>

      {resumesError && (
        <Alert tone="error" title="Could not load resumes">
          {resumesErrorObj instanceof Error ? resumesErrorObj.message : "Backend unreachable."}
        </Alert>
      )}

      {noResumes && (
        <Alert tone="warning" title="Upload a resume first">
          You need at least one saved resume before starting a run.{" "}
          <Link href="/resumes" className="font-semibold underline hover:text-amber-950">
            Go to Resume Library
          </Link>
        </Alert>
      )}

      {submitError && <Alert tone="error">{submitError}</Alert>}
      {pasteNotice && <Alert tone="warning">{pasteNotice}</Alert>}

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-6" noValidate>
        <Card className="p-4 sm:p-5 space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Recipients ({fields.length}/{MAX_LEADS})
              </h2>
              <p className="text-xs text-slate-500">
                Free tool. Copy the email and name back here. Leave email empty to let the app try
                its API providers first.
              </p>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
              <Button
                variant="secondary"
                size="sm"
                className="w-full sm:w-auto"
                onClick={() => setPasteOpen(true)}
                disabled={fields.length >= MAX_LEADS}
              >
                Paste many URLs
              </Button>
              <Button
                variant="secondary"
                size="sm"
                className="w-full sm:w-auto"
                onClick={() => append({ ...EMPTY_LEAD })}
                disabled={fields.length >= MAX_LEADS}
              >
                + Add row
              </Button>
            </div>
          </div>

          <div className="hidden lg:grid lg:grid-cols-12 lg:gap-2 border-b border-slate-200 pb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            <div className="lg:col-span-3">LinkedIn URL *</div>
            <div className="lg:col-span-2">Name</div>
            <div className="lg:col-span-2">Company</div>
            <div className="lg:col-span-1">Title</div>
            <div className="lg:col-span-2">Email</div>
            <div className="lg:col-span-2">Lookup &amp; Notes</div>
          </div>

          <div className="space-y-3 lg:space-y-0 lg:divide-y lg:divide-slate-100">
            {fields.map((field, index) => {
              const rowUrl = watchedLeads?.[index]?.url ?? "";
              const urlCheck = validateAndNormalizeLinkedInUrl(rowUrl);
              const hasInput = rowUrl.trim().length > 0;
              const isDupe = duplicateRows.has(index);
              const notesOpen = Boolean(expandedNotes[index]);
              const rowErr = errors.leads?.[index];

              return (
                <div
                  key={field.id}
                  className="rounded-xl border border-slate-200 bg-slate-50/40 p-3.5 space-y-3 lg:rounded-none lg:border-0 lg:bg-transparent lg:p-0 lg:py-2.5 lg:space-y-0 lg:grid lg:grid-cols-12 lg:gap-2 lg:items-start"
                >
                  <div className="flex items-center justify-between lg:hidden">
                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Lead {index + 1}
                    </span>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={fields.length <= 1}
                      onClick={() => remove(index)}
                      aria-label={`Remove row ${index + 1} mobile`}
                    >
                      Remove
                    </Button>
                  </div>

                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:contents">
                    <div className="sm:col-span-2 lg:col-span-3">
                      <label className="mb-1 block text-xs font-medium text-slate-700 lg:hidden">
                        LinkedIn URL *
                      </label>
                      <input
                        type="url"
                        aria-label={`Row ${index + 1} LinkedIn URL`}
                        placeholder="https://www.linkedin.com/in/jane-doe"
                        {...register(`leads.${index}.url`)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 sm:py-1.5 text-base sm:text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                      />
                      {hasInput && !urlCheck.ok && (
                        <p className="mt-1 text-xs text-rose-600">{urlCheck.error}</p>
                      )}
                      {!hasInput && rowErr?.url?.message && (
                        <p className="mt-1 text-xs text-rose-600">{rowErr.url.message}</p>
                      )}
                      {isDupe && (
                        <div className="mt-1">
                          <Badge tone="warning">Duplicate URL</Badge>
                        </div>
                      )}
                    </div>

                    <div className="lg:col-span-2">
                      <label className="mb-1 block text-xs font-medium text-slate-700 lg:hidden">
                        Name
                      </label>
                      <input
                        type="text"
                        aria-label={`Row ${index + 1} Name`}
                        placeholder="Jane Doe"
                        {...register(`leads.${index}.name`)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 sm:py-1.5 text-base sm:text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                      />
                    </div>

                    <div className="lg:col-span-2">
                      <label className="mb-1 block text-xs font-medium text-slate-700 lg:hidden">
                        Company
                      </label>
                      <input
                        type="text"
                        aria-label={`Row ${index + 1} Company`}
                        placeholder="Acme Cloud"
                        {...register(`leads.${index}.company`)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 sm:py-1.5 text-base sm:text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                      />
                    </div>

                    <div className="lg:col-span-1">
                      <label className="mb-1 block text-xs font-medium text-slate-700 lg:hidden">
                        Title
                      </label>
                      <input
                        type="text"
                        aria-label={`Row ${index + 1} Title`}
                        placeholder="VP Eng"
                        {...register(`leads.${index}.title`)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 sm:py-1.5 text-base sm:text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                      />
                    </div>

                    <div className="lg:col-span-2">
                      <label className="mb-1 block text-xs font-medium text-slate-700 lg:hidden">
                        Email
                      </label>
                      <input
                        type="email"
                        aria-label={`Row ${index + 1} Email`}
                        placeholder="optional@company.com"
                        {...register(`leads.${index}.email`)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 sm:py-1.5 text-base sm:text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                      />
                      {rowErr?.email?.message && (
                        <p className="mt-1 text-xs text-rose-600">{rowErr.email.message}</p>
                      )}
                    </div>

                    <div className="sm:col-span-2 lg:col-span-2 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          {urlCheck.ok ? (
                            <a
                              href={buildMailmeteorLookupUrl(urlCheck.normalized)}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="Free tool. Copy the email and name back here. Leave email empty to let the app try its API providers first."
                              className="inline-flex min-h-[36px] sm:min-h-0 items-center rounded-md border border-slate-300 bg-white px-2.5 py-1.5 sm:px-2 sm:py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
                            >
                              Look up email ↗
                            </a>
                          ) : (
                            <span className="inline-flex min-h-[36px] sm:min-h-0 items-center rounded-md border border-slate-200 bg-slate-100 px-2.5 py-1.5 sm:px-2 sm:py-1 text-xs text-slate-400">
                              Look up email
                            </span>
                          )}
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedNotes((prev) => ({
                                ...prev,
                                [index]: !prev[index],
                              }))
                            }
                            aria-expanded={notesOpen}
                            className="min-h-[36px] sm:min-h-0 px-1 text-xs font-medium text-slate-600 underline hover:text-slate-900"
                          >
                            {notesOpen ? "Hide notes" : "Add notes"}
                          </button>
                        </div>

                        <Button
                          variant="ghost"
                          size="sm"
                          className="hidden lg:inline-flex"
                          disabled={fields.length <= 1}
                          onClick={() => remove(index)}
                          aria-label={`Remove row ${index + 1}`}
                        >
                          Remove
                        </Button>
                      </div>

                      {notesOpen && (
                        <div>
                          <textarea
                            rows={3}
                            aria-label={`Row ${index + 1} Notes`}
                            placeholder="Paste a few lines from their profile, such as About or a recent post. Used for personalization."
                            {...register(`leads.${index}.notes`)}
                            className="w-full rounded-lg border border-slate-300 bg-white p-2 text-base sm:text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                          />
                          <p className="mt-0.5 text-[11px] text-slate-500">
                            Paste a few lines from their profile, such as About or a recent post.
                            Used for personalization.
                          </p>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </Card>

        <Card className="p-5 space-y-4">
          <h2 className="text-base font-semibold text-slate-900">Role & Drafting Settings</h2>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="run-role" className="block text-sm font-medium text-slate-800">
                Target Role *
              </label>
              <input
                id="run-role"
                type="text"
                placeholder="e.g. Senior Backend Engineer"
                {...register("role")}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
              />
              {errors.role?.message && (
                <p className="mt-1 text-xs text-rose-600">{errors.role.message}</p>
              )}
            </div>

            <div>
              <label htmlFor="run-tone" className="block text-sm font-medium text-slate-800">
                Tone
              </label>
              <select
                id="run-tone"
                {...register("tone")}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
              >
                <option value="formal">Formal</option>
                <option value="friendly">Friendly</option>
                <option value="concise">Concise</option>
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="run-jd" className="block text-sm font-medium text-slate-800">
              Job Description (optional)
            </label>
            <textarea
              id="run-jd"
              rows={3}
              placeholder="Paste key role requirements to improve resume matching and draft relevance..."
              {...register("job_description")}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
            />
          </div>

          <fieldset className="space-y-2">
            <legend className="text-sm font-medium text-slate-800">Resume Selection</legend>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-6">
              <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="radio"
                  value="auto"
                  {...register("resume_mode")}
                  className="h-4 w-4 accent-slate-900"
                />
                Let AI pick the best resume for each person
              </label>
              <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="radio"
                  value="pinned"
                  {...register("resume_mode")}
                  className="h-4 w-4 accent-slate-900"
                />
                Use one resume
              </label>
            </div>

            {resumeMode === "pinned" && (
              <div className="pt-1 max-w-sm">
                <select
                  aria-label="Choose resume to pin"
                  {...register("pinned_resume_id")}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
                >
                  <option value="">Select a resume...</option>
                  {(resumes ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.label} ({r.filename})
                    </option>
                  ))}
                </select>
                {errors.pinned_resume_id?.message && (
                  <p className="mt-1 text-xs text-rose-600">{errors.pinned_resume_id.message}</p>
                )}
              </div>
            )}
          </fieldset>
        </Card>

        <div className="flex items-center justify-end gap-3">
          <Button
            type="submit"
            className="w-full sm:w-auto"
            disabled={isSubmitting || resumesLoading || noResumes}
          >
            {isSubmitting ? "Starting run..." : "Start outreach run"}
          </Button>
        </div>
      </form>

      <Modal open={pasteOpen} onClose={() => setPasteOpen(false)} title="Paste many LinkedIn URLs">
        <div className="space-y-4">
          <p className="text-sm text-slate-600">
            Paste one LinkedIn <code className="rounded bg-slate-100 px-1">/in/</code> URL per
            line. Up to {MAX_LEADS} leads total will be added.
          </p>
          <textarea
            rows={8}
            value={pasteText}
            onChange={(e) => setPasteText(e.target.value)}
            placeholder={"https://www.linkedin.com/in/jane-doe\nhttps://www.linkedin.com/in/alex-rivera"}
            className="w-full rounded-lg border border-slate-300 bg-white p-3 font-mono text-xs text-slate-900 focus:border-slate-900 focus:outline-none focus:ring-1 focus:ring-slate-900"
          />
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="secondary" className="w-full sm:w-auto" onClick={() => setPasteOpen(false)}>
              Cancel
            </Button>
            <Button className="w-full sm:w-auto" onClick={handleBulkPaste}>
              Add URLs
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

export default function NewRunPage() {
  return (
    <Suspense
      fallback={
        <Card className="animate-pulse p-6 space-y-4">
          <div className="h-6 w-44 rounded bg-slate-200" />
          <div className="h-40 w-full rounded bg-slate-100" />
        </Card>
      }
    >
      <NewRunContent />
    </Suspense>
  );
}
