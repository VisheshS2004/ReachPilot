"""Tests for Render single-container bootstrap, API_SECRET_KEY auth, and resume file recovery."""

from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import start_render
from app.agent.resumes import ensure_resume_file_on_disk
from app.agent.state import ResumeInfo
from app.core.config import settings
from app.models.resume import Resume
from app.services.storage import LocalStorage
from tests.test_resumes import SAMPLE_RESUME_TEXT, make_pdf_bytes


async def test_api_secret_key_middleware(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "API_SECRET_KEY", "super-secret-passphrase")

    # Healthcheck stays accessible for Render probes
    health_resp = await client.get("/api/v1/health")
    assert health_resp.status_code == 200

    # Unauthenticated or wrong key returns 401
    assert (await client.get("/api/v1/resumes")).status_code == 401
    assert (
        await client.get("/api/v1/resumes", headers={"X-API-Key": "wrong"})
    ).status_code == 401

    # Valid key via X-API-Key, Bearer token, or query param passes
    assert (
        await client.get("/api/v1/resumes", headers={"X-API-Key": "super-secret-passphrase"})
    ).status_code == 200
    assert (
        await client.get(
            "/api/v1/resumes",
            headers={"Authorization": "Bearer super-secret-passphrase"},
        )
    ).status_code == 200
    assert (
        await client.get("/api/v1/resumes?api_key=super-secret-passphrase")
    ).status_code == 200


async def test_resume_file_bytes_restores_missing_disk_file(
    client: AsyncClient,
    db_session: AsyncSession,
    storage_dir: Path,
) -> None:
    pdf_bytes = make_pdf_bytes(SAMPLE_RESUME_TEXT)
    upload_resp = await client.post(
        "/api/v1/resumes",
        data={"label": "AI Backend"},
        files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 201
    resume_id = UUID(upload_resp.json()["id"])

    row = (await db_session.execute(select(Resume).where(Resume.id == resume_id))).scalar_one()
    assert row.file_bytes == pdf_bytes
    disk_file = storage_dir / row.file_path
    assert disk_file.is_file()

    # Simulate ephemeral container restart wiping local disk
    disk_file.unlink()
    assert not disk_file.exists()

    # Download endpoint restores disk copy and serves bytes
    dl_resp = await client.get(f"/api/v1/resumes/{resume_id}/file")
    assert dl_resp.status_code == 200
    assert dl_resp.content == pdf_bytes
    assert disk_file.is_file()

    # Wipe disk again and verify pre-send recovery helper restores it too
    disk_file.unlink()
    assert not disk_file.exists()
    storage = LocalStorage(storage_dir)
    info = ResumeInfo(
        id=resume_id,
        label=row.label,
        file_path=row.file_path,
        text=row.raw_text,
    )
    await ensure_resume_file_on_disk(db_session, storage, info)
    assert disk_file.read_bytes() == pdf_bytes


def test_start_render_bootstraps_gmail_token_from_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = tmp_path / "storage"
    outbox = tmp_path / "outbox"
    token = tmp_path / "secrets" / "gmail_token.json"
    creds = tmp_path / "secrets" / "gmail_credentials.json"

    monkeypatch.setenv("STORAGE_DIR", str(storage))
    monkeypatch.setenv("OUTBOX_DIR", str(outbox))
    monkeypatch.setenv("GMAIL_TOKEN_PATH", str(token))
    monkeypatch.setenv("GMAIL_CREDENTIALS_PATH", str(creds))
    monkeypatch.setenv("GMAIL_TOKEN_JSON", '{"token":"abc","refresh_token":"xyz"}')
    monkeypatch.setenv("GMAIL_CREDENTIALS_JSON", '{"installed":{"client_id":"cid"}}')

    start_render._bootstrap_filesystem_and_secrets()

    assert storage.is_dir()
    assert outbox.is_dir()
    assert token.read_text(encoding="utf-8") == '{"token":"abc","refresh_token":"xyz"}'
    assert creds.read_text(encoding="utf-8") == '{"installed":{"client_id":"cid"}}'
