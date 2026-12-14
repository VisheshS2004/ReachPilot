"""Async integration tests covering resume upload, extraction, limits, defaults, and edits."""

import io
from pathlib import Path
from uuid import UUID

import pytest
from docx import Document
from httpx import AsyncClient

from app.core.config import settings

SAMPLE_RESUME_TEXT = (
    "Jane Doe — Senior Backend Engineer\n"
    "Experience: 7 years building distributed Python services with FastAPI, PostgreSQL, "
    "SQLAlchemy, Redis, Kafka, and Docker. Designed high-throughput REST APIs, async "
    "worker pipelines, and automated CI/CD deployments on AWS."
)


def make_pdf_bytes(text: str) -> bytes:
    """Build a minimal valid single-page PDF containing the given text."""
    lines = [line for line in text.splitlines() if line] or [""]
    content_ops = ["BT", "/F1 11 Tf", "72 720 Td"]
    for idx, line in enumerate(lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx > 0:
            content_ops.append("0 -16 Td")
        content_ops.append(f"({escaped}) Tj")
    content_ops.append("ET")
    stream_bytes = "\n".join(content_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def make_docx_bytes(text: str) -> bytes:
    """Build a valid DOCX document containing the given text."""
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def test_health(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] in {"ok", "degraded"}
    assert "checks" in data
    assert data["checks"]["database"]["ok"] is True


async def test_upload_pdf_and_download(client: AsyncClient, storage_dir: Path) -> None:
    pdf_bytes = make_pdf_bytes(SAMPLE_RESUME_TEXT)
    resp = await client.post(
        "/api/v1/resumes",
        data={"label": "Backend"},
        files={"file": ("backend_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["label"] == "Backend"
    assert body["filename"] == "backend_resume.pdf"
    assert body["mime_type"] == "application/pdf"
    assert body["is_default"] is True
    assert body["summary"] is None
    assert body["skills"] is None
    assert "Senior Backend Engineer" in body["raw_text"]

    resume_id = UUID(body["id"])

    list_resp = await client.get("/api/v1/resumes")
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert len(items) == 1
    assert "raw_text" not in items[0]

    detail_resp = await client.get(f"/api/v1/resumes/{resume_id}")
    assert detail_resp.status_code == 200
    assert "raw_text" in detail_resp.json()

    dl_resp = await client.get(f"/api/v1/resumes/{resume_id}/file")
    assert dl_resp.status_code == 200
    assert dl_resp.content == pdf_bytes
    assert dl_resp.headers["content-type"] == "application/pdf"

    stored_files = list(storage_dir.rglob("*.pdf"))
    assert len(stored_files) == 1


async def test_upload_docx(client: AsyncClient) -> None:
    docx_bytes = make_docx_bytes(SAMPLE_RESUME_TEXT)
    resp = await client.post(
        "/api/v1/resumes",
        data={"label": "Platform"},
        files={
            "file": (
                "platform.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["label"] == "Platform"
    assert body["is_default"] is True
    assert "FastAPI" in body["raw_text"]


async def test_reject_wrong_type(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/resumes",
        data={"label": "Notes"},
        files={"file": ("resume.txt", b"hello " * 100, "text/plain")},
    )
    assert resp.status_code == 400


async def test_reject_oversize(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    oversized = make_pdf_bytes(SAMPLE_RESUME_TEXT) + (b"0" * (1024 * 1024 + 10))
    resp = await client.post(
        "/api/v1/resumes",
        data={"label": "TooBig"},
        files={"file": ("big.pdf", oversized, "application/pdf")},
    )
    assert resp.status_code == 413


async def test_reject_scanned_or_empty_pdf(client: AsyncClient) -> None:
    short_pdf = make_pdf_bytes("Too short")
    resp = await client.post(
        "/api/v1/resumes",
        data={"label": "Scanned"},
        files={"file": ("scanned.pdf", short_pdf, "application/pdf")},
    )
    assert resp.status_code == 422
    assert "scanned or empty" in resp.json()["detail"].lower()


async def test_reject_over_resume_limit(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MAX_RESUMES", 2)
    pdf_bytes = make_pdf_bytes(SAMPLE_RESUME_TEXT)
    for idx in range(2):
        r = await client.post(
            "/api/v1/resumes",
            data={"label": f"Role-{idx}"},
            files={"file": (f"r{idx}.pdf", pdf_bytes, "application/pdf")},
        )
        assert r.status_code == 201

    third = await client.post(
        "/api/v1/resumes",
        data={"label": "Role-2"},
        files={"file": ("r2.pdf", pdf_bytes, "application/pdf")},
    )
    assert third.status_code == 400


async def test_label_conflict(client: AsyncClient) -> None:
    pdf_bytes = make_pdf_bytes(SAMPLE_RESUME_TEXT)
    first = await client.post(
        "/api/v1/resumes",
        data={"label": "Backend"},
        files={"file": ("r1.pdf", pdf_bytes, "application/pdf")},
    )
    assert first.status_code == 201

    dup = await client.post(
        "/api/v1/resumes",
        data={"label": "Backend"},
        files={"file": ("r2.pdf", pdf_bytes, "application/pdf")},
    )
    assert dup.status_code == 409

    second = await client.post(
        "/api/v1/resumes",
        data={"label": "Frontend"},
        files={"file": ("r2.pdf", pdf_bytes, "application/pdf")},
    )
    assert second.status_code == 201
    second_id = second.json()["id"]

    rename_conflict = await client.patch(
        f"/api/v1/resumes/{second_id}",
        json={"label": "Backend"},
    )
    assert rename_conflict.status_code == 409


async def test_default_switching_and_delete_promotes_another(
    client: AsyncClient,
    storage_dir: Path,
) -> None:
    pdf_bytes = make_pdf_bytes(SAMPLE_RESUME_TEXT)
    r1 = (
        await client.post(
            "/api/v1/resumes",
            data={"label": "First"},
            files={"file": ("1.pdf", pdf_bytes, "application/pdf")},
        )
    ).json()
    r2 = (
        await client.post(
            "/api/v1/resumes",
            data={"label": "Second"},
            files={"file": ("2.pdf", pdf_bytes, "application/pdf")},
        )
    ).json()
    r3 = (
        await client.post(
            "/api/v1/resumes",
            data={"label": "Third"},
            files={"file": ("3.pdf", pdf_bytes, "application/pdf")},
        )
    ).json()

    assert r1["is_default"] is True
    assert r2["is_default"] is False
    assert r3["is_default"] is False

    # Switch default to r2
    switched = await client.patch(f"/api/v1/resumes/{r2['id']}", json={"is_default": True})
    assert switched.status_code == 200
    assert switched.json()["is_default"] is True

    r1_after = (await client.get(f"/api/v1/resumes/{r1['id']}")).json()
    assert r1_after["is_default"] is False

    # Delete current default (r2) -> most recently created remaining (r3) becomes default
    deleted = await client.delete(f"/api/v1/resumes/{r2['id']}")
    assert deleted.status_code == 204
    assert len(list(storage_dir.rglob("*.pdf"))) == 2

    remaining = (await client.get("/api/v1/resumes")).json()
    by_id = {item["id"]: item for item in remaining}
    assert by_id[r3["id"]]["is_default"] is True
    assert by_id[r1["id"]]["is_default"] is False


async def test_patch_raw_text(client: AsyncClient) -> None:
    docx_bytes = make_docx_bytes(SAMPLE_RESUME_TEXT)
    created = (
        await client.post(
            "/api/v1/resumes",
            data={"label": "ML"},
            files={
                "file": (
                    "ml.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
    ).json()

    updated_text = "Cleaned resume text with corrected formatting and skills."
    patch_resp = await client.patch(
        f"/api/v1/resumes/{created['id']}",
        json={"raw_text": updated_text, "label": "ML Engineer"},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["raw_text"] == updated_text
    assert patched["label"] == "ML Engineer"
