"""Single-container production launcher for Render (MCP servers + Alembic + Uvicorn)."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent


def _resolve_backend_path(raw: str) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path
    return (BACKEND_DIR / path).resolve()


def _bootstrap_filesystem_and_secrets() -> None:
    storage_dir = _resolve_backend_path(os.environ.get("STORAGE_DIR", "./storage"))
    outbox_dir = _resolve_backend_path(os.environ.get("OUTBOX_DIR", "./outbox"))
    token_path = _resolve_backend_path(
        os.environ.get("GMAIL_TOKEN_PATH", "./secrets/gmail_token.json")
    )
    creds_path = _resolve_backend_path(
        os.environ.get("GMAIL_CREDENTIALS_PATH", "./secrets/gmail_credentials.json")
    )

    storage_dir.mkdir(parents=True, exist_ok=True)
    outbox_dir.mkdir(parents=True, exist_ok=True)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    creds_path.parent.mkdir(parents=True, exist_ok=True)

    token_json = os.environ.get("GMAIL_TOKEN_JSON", "").strip()
    if token_json:
        token_path.write_text(token_json, encoding="utf-8")

    creds_json = os.environ.get("GMAIL_CREDENTIALS_JSON", "").strip()
    if creds_json:
        creds_path.write_text(creds_json, encoding="utf-8")


def _wait_for_port(host: str, port: int, proc: subprocess.Popen[bytes], name: str) -> None:
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        code = proc.poll()
        if code is not None:
            raise RuntimeError(f"{name} exited early with code {code}.")
        try:
            with socket.create_connection((host, port), timeout=1.0):
                return
        except OSError:
            time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for {name} on {host}:{port}.")


def main() -> int:
    """Start the 3 local MCP servers, run migrations, and serve the FastAPI app."""
    _bootstrap_filesystem_and_secrets()

    os.environ.setdefault("MCP_HOST", "127.0.0.1")
    mcp_host = os.environ["MCP_HOST"]
    profile_port = int(os.environ.setdefault("PROFILE_MCP_PORT", "8101"))
    email_port = int(os.environ.setdefault("EMAIL_MCP_PORT", "8102"))
    mail_port = int(os.environ.setdefault("MAIL_MCP_PORT", "8103"))

    os.environ.setdefault("PROFILE_MCP_URL", f"http://{mcp_host}:{profile_port}/mcp")
    os.environ.setdefault("EMAIL_MCP_URL", f"http://{mcp_host}:{email_port}/mcp")
    os.environ.setdefault("MAIL_MCP_URL", f"http://{mcp_host}:{mail_port}/mcp")

    children: list[subprocess.Popen[bytes]] = []
    shutting_down = False

    def _shutdown(*_args: object) -> None:
        nonlocal shutting_down
        if shutting_down:
            return
        shutting_down = True
        for proc in reversed(children):
            if proc.poll() is None:
                proc.terminate()
        deadline = time.monotonic() + 5.0
        for proc in children:
            remaining = max(0.1, deadline - time.monotonic())
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                proc.kill()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    try:
        mcp_specs = [
            ("profile-mcp", "mcp_servers.profile_server", profile_port),
            ("email-mcp", "mcp_servers.email_server", email_port),
            ("mail-mcp", "mcp_servers.mail_server", mail_port),
        ]
        for name, module, port in mcp_specs:
            proc = subprocess.Popen(
                [sys.executable, "-m", module],
                cwd=str(BACKEND_DIR),
            )
            children.append(proc)
            _wait_for_port(mcp_host, port, proc, name)

        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(BACKEND_DIR),
            check=True,
        )

        api_port = os.environ.get("PORT", "8000")
        api_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "0.0.0.0",
                "--port",
                str(api_port),
            ],
            cwd=str(BACKEND_DIR),
        )
        children.append(api_proc)

        while not shutting_down:
            for proc in children:
                code = proc.poll()
                if code is not None:
                    return code
            time.sleep(0.5)
        return 0
    finally:
        _shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
