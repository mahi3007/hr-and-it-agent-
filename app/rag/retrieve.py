"""Metadata-filtered retrieval & relevance grading (abstention threshold τ)."""

from __future__ import annotations

from dataclasses import dataclass

from app.ports import EmbeddingPort, RetrievedChunk, VectorStorePort


@dataclass
class RetrievalOutcome:
    chunks: list[RetrievedChunk]
    retrieval_ok: bool
    top_score: float


class PolicyRetriever:
    def __init__(
        self,
        embedder: EmbeddingPort,
        vector_store: VectorStorePort,
        *,
        top_k: int = 8,
        score_threshold: float = 0.35,
    ) -> None:
        self._embedder = embedder
        self._vector_store = vector_store
        self._top_k = top_k
        self._score_threshold = score_threshold

    async def retrieve(
        self,
        query: str,
        *,
        roles: list[str],
        category: str | None = None,
    ) -> RetrievalOutcome:
        allowed_audiences = ["employee", "all"]
        if "hr_admin" in roles:
            allowed_audiences.append("hr_admin")

        filters: dict = {
            "status": "published",
            "audience": allowed_audiences,
        }
        if category and category.upper() in {"HR", "IT"}:
            filters["category"] = category.upper()

        vec = await self._embedder.embed_query(query)
        chunks = self._vector_store.query(vec, k=self._top_k, filters=filters)

        # If category-filtered search returned nothing strong, retry across both HR & IT
        if (not chunks or chunks[0].score < self._score_threshold) and "category" in filters:
            fallback_filters = {k: v for k, v in filters.items() if k != "category"}
            chunks = self._vector_store.query(vec, k=self._top_k, filters=fallback_filters)

        if not chunks:
            return RetrievalOutcome(chunks=[], retrieval_ok=False, top_score=0.0)

        # Prefer newer effective_date when scores are nearly tied
        chunks.sort(
            key=lambda c: (round(c.score, 2), c.effective_date or ""),
            reverse=True,
        )
        top_score = max(c.score for c in chunks)
        retrieval_ok = top_score >= self._score_threshold
        return RetrievalOutcome(chunks=chunks[: self._top_k], retrieval_ok=retrieval_ok, top_score=top_score)
