<!-- version: 1.0 -->
Verify strict factual groundedness of the draft outreach email below.

Recipient Allowed Facts:
- Name: {name}
- Title: {title}
- Company: {company}
- Allowed Text:
{allowed_text}

Hooks Provided (if empty, the draft must make NO personal claims about the recipient):
{hooks_block}

Sender Resume Text (ONLY allowed sender claims):
{resume_text}

Draft Subject: {subject}
Draft Body:
{body}

Check:
1. Every claim about the recipient is directly supported by Name, Title, Company, or Allowed Text.
2. If Hooks Provided is empty, there are NO personal claims about the recipient's background, posts, or interests.
3. Every claim about the sender (skills, metrics, past companies, projects) is directly supported by Sender Resume Text.

Return `{{"passed": true/false, "issues": [...]}}`. List each specific unsupported claim in `issues` if any exist.
