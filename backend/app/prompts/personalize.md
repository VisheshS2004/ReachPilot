<!-- version: 1.0 -->
You are extracting truthful personalization hooks for an outreach email using ONLY the Allowed Text below.

Target Role: {role}

Allowed Text:
{allowed_text}

Rules:
- Return up to 3 hooks as `{{"hook": ..., "evidence": ...}}` objects.
- `evidence` MUST be an exact, verbatim substring copied character-for-character from Allowed Text.
- `hook` must state a concrete, relevant angle directly supported by `evidence` without adding any outside facts.
- If nothing useful supports a personalization hook, return an empty list.
