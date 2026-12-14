"""PDF and DOCX resume text extraction and whitespace normalization service."""

import asyncio
import io
import re

from docx import Document
from pypdf import PdfReader

MIN_EXTRACTED_CHARS = 200

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class TextExtractionError(Exception):
    """Raised when resume text cannot be extracted or looks scanned/empty."""


def normalize_whitespace(text: str) -> str:
    """Normalize line endings, horizontal spaces, and excessive blank lines."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in normalized.split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return collapsed.strip()


def _extract_pdf_sync(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        pages_text = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise TextExtractionError("Failed to read PDF file.") from exc
    return "\n\n".join(pages_text)


def _extract_docx_sync(data: bytes) -> str:
    try:
        doc = Document(io.BytesIO(data))
        chunks: list[str] = [p.text for p in doc.paragraphs if p.text]
        for table in doc.tables:
            for row in table.rows:
                row_text = " ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    chunks.append(row_text)
    except Exception as exc:
        raise TextExtractionError("Failed to read DOCX file.") from exc
    return "\n".join(chunks)


async def extract_resume_text(data: bytes, extension: str) -> str:
    """Extract and normalize text from a PDF or DOCX payload."""
    ext = extension.lower()
    if ext == ".pdf":
        raw = await asyncio.to_thread(_extract_pdf_sync, data)
    elif ext == ".docx":
        raw = await asyncio.to_thread(_extract_docx_sync, data)
    else:
        raise TextExtractionError(f"Unsupported file extension: {extension}")

    cleaned = normalize_whitespace(raw)
    if len(cleaned) < MIN_EXTRACTED_CHARS:
        raise TextExtractionError(
            f"Extracted text is under {MIN_EXTRACTED_CHARS} characters; "
            "the file looks scanned or empty."
        )
    return cleaned
