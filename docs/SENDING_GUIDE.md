# Sending & Deliverability Guide

Cold outreach only works if emails reach the primary inbox and respect recipient consent. Follow these guardrails before enabling `ALLOW_SEND=true` or switching `MAIL_PROVIDER=gmail`.

---

## 1. Domain Authentication (SPF, DKIM, DMARC)

Before sending outreach from a custom domain (or Google Workspace account):

1. **SPF (Sender Policy Framework)**: Publish a `TXT` record authorizing Google Workspace (or your SMTP provider):
   ```text
   v=spf1 include:_spf.google.com ~all
   ```
2. **DKIM (DomainKeys Identified Mail)**: Enable 2048-bit DKIM signing in Google Workspace Admin -> Apps -> Gmail -> Authenticate Email and publish the `._domainkey` `TXT` record.
3. **DMARC (Domain-based Message Authentication, Reporting & Conformance)**: Start with monitoring (`p=none`), then move to `p=quarantine` / `p=reject`:
   ```text
   v=DMARC1; p=quarantine; rua=mailto:dmarc@yourdomain.com; pct=100
   ```

Verify all three using `dig TXT` or Gmail's *"Show original"* before starting volume outreach.

---

## 2. Inbox Warm-Up Schedule

If using a brand-new domain or mailbox, ramp volume gradually over 3–4 weeks:

| Week | Suggested `MAX_EMAILS_PER_DAY` | Notes |
| --- | --- | --- |
| Week 1 | `3–5` | Send to engaged contacts/colleagues first; reply naturally |
| Week 2 | `5–10` | Keep default `MAX_EMAILS_PER_DAY=10`, monitor bounces |
| Week 3+ | `10–20` | Keep drafts reviewed manually; stop if bounce rate exceeds 2% |

---

## 3. Daily Limits & Contact Cooldowns

- **`MAX_EMAILS_PER_DAY` (default `10`)**: Enforced in `send_service`. Both `draft_created` and `sent` outcomes count toward the daily UTC quota shown in the UI (`Daily quota: X/10 left`).
- **`CONTACT_COOLDOWN_DAYS` (default `30`)**: Every approved recipient is logged in `contact_log`. Any repeat attempt to contact the same email within `CONTACT_COOLDOWN_DAYS` is automatically skipped with a clear reason.
- **`ALLOW_SEND` (default `false`)**: Keep `ALLOW_SEND=false` in dev and testing so approved leads create Gmail Drafts (or `.eml` files in `backend/outbox/` under `MAIL_PROVIDER=mock`) for final manual inspection.
- **Risky / catch-all addresses**: Requires explicit checkbox acknowledgement (`acknowledge_risky=true`) on each review card and is excluded from `"Approve all ready"`.

---

## 4. Opt-Out Wording & Do-Not-Contact Suppression

Keep opt-out phrasing brief, polite, and non-deceptive—for example:

> *If now isn't the right time or you'd prefer I don't follow up, just reply "no thanks" and I'll remove you right away.*

When someone asks not to be contacted (or a company domain should never be emailed):

1. Open **Safety** (`/safety`) in the web UI (or call `POST /api/v1/do-not-contact`).
2. Add either the specific email address (`person@company.com`) or full domain (`company.com`) with a short reason.
3. All future runs—including user-supplied emails—are blocked at `send_service` before draft creation or sending.
