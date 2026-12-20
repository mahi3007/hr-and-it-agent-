"""Page-preserving document parser with magic-byte validation and safety caps."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}


@dataclass
class ParsedPage:
    page_number: int
    text: str


@dataclass
class ParsedDocument:
    filename: str
    sha256: str
    pages: list[ParsedPage]


class DocumentParseError(ValueError):
    """Raised on unsupported, unsafe, or empty/scanned documents."""


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_magic_bytes(ext: str, data: bytes) -> None:
    if ext == ".pdf" and not data.startswith(b"%PDF-"):
        raise DocumentParseError("File does not have a valid PDF header.")
    if ext == ".docx" and not data.startswith(b"PK\x03\x04"):
        raise DocumentParseError("File does not have a valid DOCX (ZIP) header.")
    if ext in {".md", ".txt"}:
        if b"\x00" in data[:1024]:
            raise DocumentParseError("Binary content detected in text file.")


def parse_document_bytes(
    data: bytes,
    filename: str,
    *,
    max_bytes: int = 15 * 1024 * 1024,
    max_pages: int = 200,
) -> ParsedDocument:
    if not data:
        raise DocumentParseError("Uploaded file is empty.")
    if len(data) > max_bytes:
        raise DocumentParseError(f"File exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentParseError(f"Unsupported file type '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}")

    _validate_magic_bytes(ext, data)
    sha = compute_sha256(data)

    if ext == ".pdf":
        pages = _parse_pdf(data, max_pages=max_pages)
    elif ext == ".docx":
        pages = _parse_docx(data, max_pages=max_pages)
    else:
        text = data.decode("utf-8", errors="replace").strip()
        if not text:
            raise DocumentParseError("Text document contains no readable content.")
        pages = [ParsedPage(page_number=1, text=text)]

    non_empty = [p for p in pages if p.text.strip()]
    if not non_empty:
        raise DocumentParseError(
            "No extractable text found (scanned PDFs without a text layer are rejected in v1)."
        )
    return ParsedDocument(filename=Path(filename).name, sha256=sha, pages=non_empty)


def _parse_pdf(data: bytes, *, max_pages: int) -> list[ParsedPage]:
    # Prefer PyMuPDF (fitz) for accurate page extraction; fallback to pypdf
    try:
        import pymupdf

        doc = pymupdf.open(stream=data, filetype="pdf")
        try:
            if doc.page_count > max_pages:
                raise DocumentParseError(f"PDF exceeds maximum page limit ({max_pages}).")
            return [
                ParsedPage(page_number=i + 1, text=doc.load_page(i).get_text("text") or "")
                for i in range(doc.page_count)
            ]
        finally:
            doc.close()
    except ImportError:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > max_pages:
            raise DocumentParseError(f"PDF exceeds maximum page limit ({max_pages}).")
        return [
            ParsedPage(page_number=i + 1, text=page.extract_text() or "")
            for i, page in enumerate(reader.pages)
        ]


def _parse_docx(data: bytes, *, max_pages: int) -> list[ParsedPage]:
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(data))
    lines: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            prefix = "# " if para.style and "heading" in para.style.name.lower() else ""
            lines.append(f"{prefix}{para.text.strip()}")
    if not lines:
        raise DocumentParseError("DOCX file contains no readable text.")
    # Paginate roughly every 40 paragraphs for stable references
    page_size = 40
    pages: list[ParsedPage] = []
    for idx in range(0, len(lines), page_size):
        page_num = (idx // page_size) + 1
        if page_num > max_pages:
            break
        pages.append(ParsedPage(page_number=page_num, text="\n\n".join(lines[idx : idx + page_size])))
    return pages
