"""Heading-aware, page-preserving chunker (~500 tokens target, ~80 token overlap)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.rag.parse import ParsedDocument

_HEADING_RE = re.compile(
    r"^(#{1,4}\s+.+|\d+(\.\d+)*\.?\s+[A-Z][A-Za-z0-9 &/\-:,()]{2,80}|[A-Z][A-Z0-9 &/\-]{4,60})$"
)


@dataclass
class DocumentChunk:
    chunk_id: str
    doc_id: str
    title: str
    category: str
    audience: str
    version: str
    effective_date: str | None
    page_start: int
    page_end: int
    section: str
    text: str
    sha256: str
    status: str = "published"

    def to_payload(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "category": self.category,
            "audience": self.audience,
            "version": self.version,
            "effective_date": self.effective_date,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section": self.section,
            "text": self.text,
            "sha256": self.sha256,
            "status": self.status,
        }


def _detect_heading(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 95:
        return None
    if stripped.endswith((".", "?", ";")):
        return None
    if _HEADING_RE.match(stripped):
        return re.sub(r"^#{1,4}\s+", "", stripped).strip()
    return None


def chunk_document(
    parsed: ParsedDocument,
    *,
    doc_id: str,
    title: str,
    category: str,
    audience: str = "employee",
    version: str = "1.0",
    effective_date: str | None = None,
    chunk_size: int = 1600,
    chunk_overlap: int = 260,
    status: str = "published",
) -> list[DocumentChunk]:
    """Split each page by detected section headings first, then recursively."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    chunks: list[DocumentChunk] = []
    current_section = "General"

    for page in parsed.pages:
        lines = page.text.splitlines()
        sections: list[tuple[str, list[str]]] = []
        buf: list[str] = []

        for line in lines:
            heading = _detect_heading(line)
            if heading:
                if buf and "".join(buf).strip():
                    sections.append((current_section, buf))
                current_section = heading
                buf = [line]
            else:
                buf.append(line)
        if buf and "".join(buf).strip():
            sections.append((current_section, buf))

        for sec_name, sec_lines in sections:
            sec_text = "\n".join(sec_lines).strip()
            if not sec_text:
                continue
            pieces = splitter.split_text(sec_text)
            for piece in pieces:
                cleaned = piece.strip()
                if len(cleaned) < 25:
                    continue
                chunk_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}:{page.page_number}:{len(chunks)}:{cleaned[:40]}"))
                chunks.append(
                    DocumentChunk(
                        chunk_id=chunk_id,
                        doc_id=doc_id,
                        title=title,
                        category=category.upper(),
                        audience=audience,
                        version=version,
                        effective_date=effective_date,
                        page_start=page.page_number,
                        page_end=page.page_number,
                        section=sec_name,
                        text=cleaned,
                        sha256=parsed.sha256,
                        status=status,
                    )
                )

    return chunks
