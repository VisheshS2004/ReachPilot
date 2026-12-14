<!-- version: 1.0 -->
You are selecting the single most relevant candidate resume for a job outreach email.

Target Role: {role}
Job Description: {job_description}

Recipient Context:
- Title: {recipient_title}
- Company: {recipient_company}
- Notes: {recipient_notes}

Available Resumes:
{resumes_block}

Instructions:
- Return the exact `resume_id` from the list above that best fits the target role and recipient context.
- `reason`: at most 2 concise sentences explaining why this resume fits best.
- `confidence`: float between 0.0 and 1.0 reflecting match strength.
- `runner_up_id`: optional second-best `resume_id` from the list (or null).
