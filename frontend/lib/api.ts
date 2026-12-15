// Typed FastAPI v1 API client matching backend Pydantic OpenAPI schemas.

const RAW_BASE_URL = (process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000")
  .trim()
  .replace(/\/+$/, "")
  .replace(/\/api\/v1$/, "");

export const API_V1_BASE = `${RAW_BASE_URL}/api/v1`;
export const API_KEY_STORAGE_KEY = "outreach_api_key";
export const API_UNAUTHORIZED_EVENT = "outreach:unauthorized";

export function getStoredApiKey(): string {
  if (typeof window !== "undefined") {
    try {
      const saved = window.localStorage.getItem(API_KEY_STORAGE_KEY);
      if (saved && saved.trim()) {
        return saved.trim();
      }
    } catch {
      // Ignore storage access restrictions
    }
  }
  return (process.env.NEXT_PUBLIC_API_KEY || "").trim();
}

export function setStoredApiKey(key: string): void {
  if (typeof window === "undefined") return;
  try {
    const trimmed = key.trim();
    if (trimmed) {
      window.localStorage.setItem(API_KEY_STORAGE_KEY, trimmed);
    } else {
      window.localStorage.removeItem(API_KEY_STORAGE_KEY);
    }
  } catch {
    // Ignore storage access restrictions
  }
}

export interface ResumeListItem {
  id: string;
  user_id: string;
  label: string;
  filename: string;
  mime_type: string;
  candidate_name: string | null;
  summary: string | null;
  skills: string[] | null;
  domains: string[] | null;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface ResumeDetail extends ResumeListItem {
  raw_text: string;
}

export interface ResumeUpdatePayload {
  label?: string;
  is_default?: boolean;
  raw_text?: string;
}

export interface LeadInputPayload {
  url: string;
  name?: string | null;
  company?: string | null;
  title?: string | null;
  email?: string | null;
  notes?: string | null;
}

export type ToneOption = "formal" | "friendly" | "concise";
export type ResumeMode = "auto" | "pinned";

export interface RunCreatePayload {
  leads: LeadInputPayload[];
  role: string;
  job_description?: string | null;
  tone: string;
  resume_mode: ResumeMode;
  pinned_resume_id?: string | null;
  send_mode?: "draft" | "send";
}

export interface RunCreatedResponse {
  run_id: string;
}

export interface LeadProfile {
  name?: string | null;
  first_name?: string | null;
  title?: string | null;
  company?: string | null;
  company_domain?: string | null;
  location?: string | null;
  about?: string | null;
  notes?: string | null;
  allowed_text?: string | null;
}

export interface LeadHook {
  hook: string;
  evidence?: string | null;
}

export interface LeadResponse {
  id: string;
  run_id: string;
  url: string;
  user_name: string | null;
  user_company: string | null;
  user_title: string | null;
  user_email: string | null;
  user_notes: string | null;
  profile: LeadProfile | null;
  email: string | null;
  email_status: string | null;
  email_provider: string | null;
  email_source: string | null;
  manual_lookup_url: string | null;
  person: Record<string, unknown> | null;
  status: string;
  skip_reason: string | null;
  selected_resume_id: string | null;
  resume_reason: string | null;
  resume_confidence: number | null;
  hooks: LeadHook[] | null;
  subject: string | null;
  body: string | null;
  critique_notes: string[] | null;
  error: string | null;
  mail_draft_id: string | null;
  sent_at: string | null;
  updated_at: string;
}

export interface LeadDisplayInfo {
  name: string;
  title: string | null;
  company: string | null;
}

export function getLeadDisplayInfo(lead: LeadResponse): LeadDisplayInfo {
  const personName =
    typeof lead.person?.full_name === "string"
      ? lead.person.full_name
      : typeof lead.person?.name === "string"
        ? lead.person.name
        : null;
  const personTitle = typeof lead.person?.title === "string" ? lead.person.title : null;
  const personCompany = typeof lead.person?.company === "string" ? lead.person.company : null;

  const slugMatch = lead.url.match(/linkedin\.com\/in\/([^/?#]+)/i);
  const slugFallback = slugMatch ? decodeURIComponent(slugMatch[1]) : lead.url;

  return {
    name: lead.profile?.name || personName || lead.user_name || slugFallback,
    title: lead.profile?.title || personTitle || lead.user_title || null,
    company: lead.profile?.company || personCompany || lead.user_company || null,
  };
}

export interface RunSummaryResponse {
  id: string;
  user_id: string;
  role: string;
  job_description: string | null;
  tone: string;
  resume_mode: string;
  pinned_resume_id: string | null;
  status: string;
  send_mode: string;
  created_at: string;
  completed_at: string | null;
}

export interface RunDetailResponse extends RunSummaryResponse {
  leads: LeadResponse[];
}

export interface CreditUsageItem {
  provider: string;
  month: string;
  used: number;
  limit: number | null;
  remaining: number | null;
  percent_used?: number | null;
  warning?: string | null;
}

export interface RuntimeConfig {
  allow_send: boolean;
  allow_risky_emails: boolean;
  max_emails_per_day?: number;
  emails_used_today?: number;
  emails_remaining_today?: number;
  contact_cooldown_days?: number;
}

export interface DoNotContactEntry {
  id: string;
  user_id: string;
  entry_type: "email" | "domain";
  value: string;
  reason: string | null;
  created_at: string;
}

export interface DoNotContactCreatePayload {
  value: string;
  entry_type?: "email" | "domain" | null;
  reason?: string | null;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as {
      detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>;
    };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      return body.detail
        .map((item) => {
          const field = item.loc ? item.loc[item.loc.length - 1] : undefined;
          return field ? `${String(field)}: ${item.msg || "Invalid value"}` : item.msg || "Invalid input";
        })
        .join("; ");
    }
  } catch {
    // Fall back to HTTP status text when body is not JSON.
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const apiKey = getStoredApiKey();
  const response = await fetch(`${API_V1_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(apiKey ? { "X-API-Key": apiKey } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    if (response.status === 401 && typeof window !== "undefined") {
      window.dispatchEvent(new Event(API_UNAUTHORIZED_EVENT));
    }
    throw new ApiError(response.status, await parseErrorDetail(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function listResumes(): Promise<ResumeListItem[]> {
  return requestJson<ResumeListItem[]>("/resumes");
}

export function getResume(resumeId: string): Promise<ResumeDetail> {
  return requestJson<ResumeDetail>(`/resumes/${encodeURIComponent(resumeId)}`);
}

export function uploadResume(file: File, label: string): Promise<ResumeDetail> {
  const form = new FormData();
  form.append("file", file);
  form.append("label", label);
  return requestJson<ResumeDetail>("/resumes", { method: "POST", body: form });
}

export function updateResume(
  resumeId: string,
  payload: ResumeUpdatePayload,
): Promise<ResumeDetail> {
  return requestJson<ResumeDetail>(`/resumes/${encodeURIComponent(resumeId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteResume(resumeId: string): Promise<void> {
  return requestJson<void>(`/resumes/${encodeURIComponent(resumeId)}`, {
    method: "DELETE",
  });
}

export function analyzeResume(resumeId: string): Promise<ResumeDetail> {
  return requestJson<ResumeDetail>(`/resumes/${encodeURIComponent(resumeId)}/analyze`, {
    method: "POST",
  });
}

export function listRuns(): Promise<RunSummaryResponse[]> {
  return requestJson<RunSummaryResponse[]>("/runs");
}

export function createRun(payload: RunCreatePayload): Promise<RunCreatedResponse> {
  return requestJson<RunCreatedResponse>("/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export interface ReviewDecisionPayload {
  lead_id: string;
  action: "approve" | "skip";
  subject?: string | null;
  body?: string | null;
  resume_id?: string | null;
  acknowledge_risky?: boolean;
}

export interface ReviewRequestPayload {
  decisions: ReviewDecisionPayload[];
  send_mode?: "draft" | "send";
}

export interface RegeneratePayload {
  instruction?: string | null;
  resume_id?: string | null;
}

export interface LeadEmailUpdatePayload {
  email?: string | null;
  name?: string | null;
  company?: string | null;
  title?: string | null;
  notes?: string | null;
}

export interface LateApprovePayload {
  subject?: string | null;
  body?: string | null;
  resume_id?: string | null;
  acknowledge_risky?: boolean;
  send_mode?: "draft" | "send";
}

export function getRunEventsUrl(runId: string): string {
  const base = `${API_V1_BASE}/runs/${encodeURIComponent(runId)}/events`;
  const apiKey = getStoredApiKey();
  return apiKey ? `${base}?api_key=${encodeURIComponent(apiKey)}` : base;
}

export function getRun(runId: string): Promise<RunDetailResponse> {
  return requestJson<RunDetailResponse>(`/runs/${encodeURIComponent(runId)}`);
}

export function reviewRun(
  runId: string,
  payload: ReviewRequestPayload,
): Promise<RunDetailResponse> {
  return requestJson<RunDetailResponse>(`/runs/${encodeURIComponent(runId)}/review`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function regenerateLead(
  runId: string,
  leadId: string,
  payload: RegeneratePayload,
): Promise<LeadResponse> {
  return requestJson<LeadResponse>(
    `/runs/${encodeURIComponent(runId)}/leads/${encodeURIComponent(leadId)}/regenerate`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function submitLeadEmail(
  runId: string,
  leadId: string,
  payload: LeadEmailUpdatePayload,
): Promise<LeadResponse> {
  return requestJson<LeadResponse>(
    `/runs/${encodeURIComponent(runId)}/leads/${encodeURIComponent(leadId)}/email`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function approveLateLead(
  runId: string,
  leadId: string,
  payload: LateApprovePayload,
): Promise<LeadResponse> {
  return requestJson<LeadResponse>(
    `/runs/${encodeURIComponent(runId)}/leads/${encodeURIComponent(leadId)}/approve`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function getUsage(): Promise<CreditUsageItem[]> {
  return requestJson<CreditUsageItem[]>("/usage");
}

export function getRuntimeConfig(): Promise<RuntimeConfig> {
  return requestJson<RuntimeConfig>("/config");
}

export function listDoNotContact(): Promise<DoNotContactEntry[]> {
  return requestJson<DoNotContactEntry[]>("/do-not-contact");
}

export function addDoNotContact(
  payload: DoNotContactCreatePayload,
): Promise<DoNotContactEntry> {
  return requestJson<DoNotContactEntry>("/do-not-contact", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteDoNotContact(entryId: string): Promise<void> {
  return requestJson<void>(`/do-not-contact/${encodeURIComponent(entryId)}`, {
    method: "DELETE",
  });
}
