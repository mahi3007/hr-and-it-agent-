"""Document ingestion pipeline: validate -> quarantine -> injection scan -> chunk -> embed -> publish."""

from __future__ import annotations

from dataclasses import dataclass

from app.db.repositories import AppRepository
from app.guardrails.injection_rules import scan_document_chunk
from app.ports import EmbeddingPort, VectorStorePort
from app.rag.chunk import chunk_document
from app.rag.parse import DocumentParseError, parse_document_bytes


class DocumentInjectionError(ValueError):
    """Raised when an uploaded document fails indirect prompt-injection scanning."""


@dataclass
class IngestOutcome:
    doc_id: str
    status: str
    chunks: int
    skipped_duplicate: bool = False
    superseded_docs: list[str] | None = None


class IngestionService:
    def __init__(
        self,
        repo: AppRepository,
        embedder: EmbeddingPort,
        vector_store: VectorStorePort,
        *,
        max_bytes: int = 15 * 1024 * 1024,
        max_pages: int = 200,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        self._vector_store = vector_store
        self._max_bytes = max_bytes
        self._max_pages = max_pages

    async def ingest_bytes(
        self,
        data: bytes,
        *,
        filename: str,
        title: str,
        category: str,
        version: str = "1.0",
        effective_date: str | None = None,
        audience: str = "employee",
        uploaded_by: str | None = None,
        auto_publish: bool = False,
    ) -> IngestOutcome:
        parsed = parse_document_bytes(
            data,
            filename,
            max_bytes=self._max_bytes,
            max_pages=self._max_pages,
        )
        cat = category.upper()
        if cat not in {"HR", "IT"}:
            raise DocumentParseError("Category must be 'HR' or 'IT'.")
        if audience not in {"employee", "hr_admin", "all"}:
            raise DocumentParseError("Audience must be 'employee', 'hr_admin', or 'all'.")

        # Dedup by sha256
        existing = self._repo.get_document_by_sha256(parsed.sha256)
        if existing:
            if auto_publish and existing["status"] == "quarantined":
                return await self.publish_document(existing["doc_id"], data=data, filename=filename)
            return IngestOutcome(
                doc_id=existing["doc_id"],
                status=existing["status"],
                chunks=int(existing.get("chunk_count") or 0),
                skipped_duplicate=True,
            )

        # Create quarantined record first
        doc_row = self._repo.create_document(
            title=title,
            filename=parsed.filename,
            category=cat,
            audience=audience,
            version=version,
            effective_date=effective_date,
            sha256=parsed.sha256,
            uploaded_by=uploaded_by,
            status="quarantined",
        )
        doc_id = str(doc_row["doc_id"])

        # Chunk and scan for indirect prompt injection BEFORE embedding or publishing
        chunks = chunk_document(
            parsed,
            doc_id=doc_id,
            title=title,
            category=cat,
            audience=audience,
            version=version,
            effective_date=effective_date,
            status="quarantined",
        )
        if not chunks:
            self._repo.update_document_status(doc_id, "rejected", detail="No usable chunks produced.")
            raise DocumentParseError("Document produced no usable text chunks.")

        for ch in chunks:
            scan = scan_document_chunk(ch.text)
            if scan.is_blocked:
                self._repo.update_document_status(
                    doc_id,
                    "rejected",
                    detail=f"Injection scan blocked chunk (rule={scan.reason_code}, page={ch.page_start})",
                )
                raise DocumentInjectionError(
                    f"Document rejected by injection scanner on page {ch.page_start} ({scan.reason_code})."
                )

        if not auto_publish:
            # Embed and index under status='quarantined' (not returned in employee queries)
            texts = [f"{ch.title} | {ch.section}\n{ch.text}" for ch in chunks]
            vectors = await self._embedder.embed_texts(texts)
            payloads = [ch.to_payload() for ch in chunks]
            self._vector_store.upsert_chunks(payloads, vectors)
            self._repo.update_document_status(
                doc_id, "quarantined", chunk_count=len(chunks), detail="Indexed in quarantine."
            )
            return IngestOutcome(doc_id=doc_id, status="quarantined", chunks=len(chunks))

        # Auto-publish path (used by CLI seed ingestion)
        payloads = [{**ch.to_payload(), "status": "published"} for ch in chunks]
        texts = [f"{ch.title} | {ch.section}\n{ch.text}" for ch in chunks]
        vectors = await self._embedder.embed_texts(texts)
        self._vector_store.upsert_chunks(payloads, vectors)
        superseded = self._repo.supersede_older_versions(title, cat, doc_id)
        for old_id in superseded:
            self._vector_store.delete_by_doc(old_id)
        self._repo.update_document_status(
            doc_id, "published", chunk_count=len(chunks), detail="Published via ingestion."
        )
        return IngestOutcome(doc_id=doc_id, status="published", chunks=len(chunks), superseded_docs=superseded)

    async def publish_document(
        self,
        doc_id: str,
        *,
        data: bytes | None = None,
        filename: str | None = None,
    ) -> IngestOutcome:
        doc = self._repo.get_document(doc_id)
        if not doc:
            raise KeyError("Document not found.")
        if doc["status"] == "rejected":
            raise ValueError("Rejected documents cannot be published.")
        if doc["status"] == "published":
            return IngestOutcome(doc_id=doc_id, status="published", chunks=int(doc.get("chunk_count") or 0))

        # Re-read cached chunks or re-parse when provided
        if data is not None and filename is not None:
            parsed = parse_document_bytes(
                data, filename, max_bytes=self._max_bytes, max_pages=self._max_pages
            )
            chunks = chunk_document(
                parsed,
                doc_id=doc_id,
                title=doc["title"],
                category=doc["category"],
                audience=doc["audience"],
                version=doc["version"],
                effective_date=doc.get("effective_date"),
                status="published",
            )
            payloads = [ch.to_payload() for ch in chunks]
            texts = [f"{ch.title} | {ch.section}\n{ch.text}" for ch in chunks]
            vectors = await self._embedder.embed_texts(texts)
            self._vector_store.delete_by_doc(doc_id)
            self._vector_store.upsert_chunks(payloads, vectors)
            chunk_count = len(chunks)
        else:
            # Update payload status in Qdrant for existing quarantined points
            chunk_count = int(doc.get("chunk_count") or 0)
            self._promote_qdrant_status(doc_id)

        superseded = self._repo.supersede_older_versions(doc["title"], doc["category"], doc_id)
        for old_id in superseded:
            self._vector_store.delete_by_doc(old_id)

        self._repo.update_document_status(
            doc_id, "published", chunk_count=chunk_count, detail="Published by HR admin."
        )
        return IngestOutcome(doc_id=doc_id, status="published", chunks=chunk_count, superseded_docs=superseded)

    def _promote_qdrant_status(self, doc_id: str) -> None:
        client = getattr(self._vector_store, "_client", None)
        collection = getattr(self._vector_store, "_collection", None)
        if client is None or collection is None:
            return
        from qdrant_client.http import models as qmodels

        client.set_payload(
            collection_name=collection,
            payload={"status": "published"},
            points=qmodels.Filter(
                must=[qmodels.FieldCondition(key="doc_id", match=qmodels.MatchValue(value=doc_id))]
            ),
            wait=True,
        )
