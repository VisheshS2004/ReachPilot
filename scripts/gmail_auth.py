"""One-time Google OAuth desktop login script saving Gmail compose token to backend/secrets/."""

import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from mcp_servers.config import mcp_settings  # noqa: E402
from mcp_servers.mail_provider import GMAIL_SCOPES  # noqa: E402


def main() -> None:
    """Run local OAuth browser flow and store the Gmail token JSON in backend/secrets/."""
    creds_path = mcp_settings.resolve_backend_path(mcp_settings.GMAIL_CREDENTIALS_PATH)
    token_path = mcp_settings.resolve_backend_path(mcp_settings.GMAIL_TOKEN_PATH)

    if not creds_path.is_file():
        raise FileNotFoundError(
            f"OAuth desktop client file not found at {creds_path}. "
            "Download it from Google Cloud Console and place it there first."
        )

    token_path.parent.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), GMAIL_SCOPES)
    creds = flow.run_local_server(port=0)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    print(f"Saved Gmail OAuth token to {token_path}")


if __name__ == "__main__":
    main()
