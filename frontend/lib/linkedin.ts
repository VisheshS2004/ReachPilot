// Client-side LinkedIn /in/ URL validation, normalization, and Mailmeteor link builder.

export type LinkedInValidation =
  | { ok: true; normalized: string }
  | { ok: false; error: string };

export function validateAndNormalizeLinkedInUrl(rawUrl: string): LinkedInValidation {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return { ok: false, error: "LinkedIn URL is required." };
  }

  const withScheme = trimmed.includes("://") ? trimmed : `https://${trimmed}`;
  let parsed: URL;
  try {
    parsed = new URL(withScheme);
  } catch {
    return { ok: false, error: "Enter a valid LinkedIn /in/ URL." };
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ok: false, error: "URL must start with http:// or https://." };
  }

  const host = parsed.hostname.toLowerCase();
  const isLinkedInHost =
    host === "linkedin.com" || host === "www.linkedin.com" || host.endsWith(".linkedin.com");
  if (!isLinkedInHost) {
    return { ok: false, error: "URL must be on linkedin.com." };
  }

  const parts = parsed.pathname.split("/").filter(Boolean);
  if (parts.length < 2 || parts[0].toLowerCase() !== "in" || !parts[1]) {
    return { ok: false, error: "URL must be a linkedin.com/in/<profile> URL." };
  }

  const slug = parts[1].toLowerCase();
  return { ok: true, normalized: `https://www.linkedin.com/in/${slug}` };
}

export function buildMailmeteorLookupUrl(rawOrNormalizedUrl: string): string {
  const check = validateAndNormalizeLinkedInUrl(rawOrNormalizedUrl);
  const target = check.ok ? check.normalized : rawOrNormalizedUrl.trim();
  return `https://mailmeteor.com/tools/linkedin-email-finder?linkedin-url=${encodeURIComponent(target)}`;
}
