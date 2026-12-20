"""CLI script to ingest sample HR & IT policy documents into Postgres + Qdrant."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from app.adapters.vector_adapter import QdrantVectorStoreAdapter
from app.config import get_settings
from app.db.repositories import AppRepository
from app.db.session import close_all_pools, get_pool
from app.rag.embed import OllamaEmbeddingAdapter, OpenAIEmbeddingAdapter
from app.rag.ingest import IngestionService

SAMPLE_MANIFEST = [
    ("hr/Employee_Leave_Policy.pdf", "Employee Leave Policy", "HR", "2.1", "2026-01-01", "employee"),
    ("hr/Work_From_Home_Policy.pdf", "Work From Home Policy", "HR", "1.4", "2026-01-15", "employee"),
    ("hr/HR_Admin_Internal_Procedure.pdf", "HR Admin Internal Audit Procedure", "HR", "1.0", "2026-01-01", "hr_admin"),
    ("it/Password_Reset_and_Security_Guide.pdf", "Password Reset and Account Security Guide", "IT", "3.0", "2026-02-01", "employee"),
    ("it/VPN_and_Laptop_Troubleshooting_Manual.pdf", "VPN and Laptop Troubleshooting Manual", "IT", "2.3", "2026-02-10", "employee"),
]


async def run() -> None:
    settings = get_settings()
    docs_dir = Path(settings.documents_dir)
    if not docs_dir.exists():
        docs_dir = Path("documents")

    pool = get_pool(settings.app_db_url)
    repo = AppRepository(pool)

    if settings.embedding_provider == "openai":
        embedder = OpenAIEmbeddingAdapter(
            api_key=settings.openai_api_key,
            model=settings.embedding_model,
            base_url=settings.openai_base_url,
        )
    else:
        embedder = OllamaEmbeddingAdapter(
            base_url=settings.ollama_base_url,
            model=settings.embedding_model,
        )

    vs = QdrantVectorStoreAdapter(
        url=settings.qdrant_url,
        collection_name=settings.qdrant_collection,
        api_key=settings.qdrant_api_key,
    )
    service = IngestionService(repo, embedder, vs)

    for rel_path, title, category, version, effective_date, audience in SAMPLE_MANIFEST:
        fpath = docs_dir / rel_path
        if not fpath.exists():
            print(f"SKIP missing file: {fpath}")
            continue
        data = fpath.read_bytes()
        outcome = await service.ingest_bytes(
            data,
            filename=fpath.name,
            title=title,
            category=category,
            version=version,
            effective_date=effective_date,
            audience=audience,
            uploaded_by="E102",
            auto_publish=True,
        )
        print(
            f"Ingested {fpath.name}: doc_id={outcome.doc_id} status={outcome.status} "
            f"chunks={outcome.chunks} skipped_duplicate={outcome.skipped_duplicate}"
        )

    close_all_pools()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except Exception as exc:
        print(f"Ingestion failed: {exc}", file=sys.stderr)
        sys.exit(1)
