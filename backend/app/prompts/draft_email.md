<!-- version: 1.0 -->
Write a concise, grounded cold outreach email to a hiring contact.

Target Role: {role}
Job Description: {job_description}
Tone: {tone}

Recipient Facts (ONLY allowed recipient claims):
- First Name: {first_name}
- Full Name: {name}
- Title: {title}
- Company: {company}
- Allowed Text:
{allowed_text}

Personalization Hooks (at most 1 may be used; if empty, use a role-focused opening with NO personal claims about the recipient):
{hooks_block}

Selected Resume ({resume_label}):
Candidate Sign-off Name: {signoff_name}
Resume Text (ONLY allowed sender claims):
{resume_text}

Critique Issues to Fix (empty on first draft):
{critique_issues}

User Regeneration Instruction (optional):
{instruction}

Hard Constraints:
1. Subject: 60 characters or fewer, clear and relevant.
2. Body: 120 words or fewer.
3. Greet the recipient by their first name (`{first_name}` if provided).
4. If hooks are empty, open with a role-focused sentence and make NO personal claims about the recipient. If hooks are present, use at most ONE hook.
5. Include 1-2 sentences of relevant sender experience taken ONLY from the selected resume (never invent numbers, employers, or projects).
6. Make one clear ask and explicitly mention that the resume is attached.
7. Sign off with `{signoff_name}`.
8. Zero placeholders (no `[...]`, no `{{...}}`) and zero emojis.
9. Every claim about the recipient must come ONLY from name, title, company, or Allowed Text.
