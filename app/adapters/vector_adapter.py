"""Qdrant vector store adapter implementing VectorStorePort."""

from __future__ import annotations

from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.ports import RetrievedChunk


class QdrantVectorStoreAdapter:
    def __init__(self, url: str, collection_name: str, api_key: str = "") -> None:
        self._client = QdrantClient(url=url, api_key=api_key or None, timeout=30)
        self._collection = collection_name

    def ensure_collection(self, dim: int) -> None:
        collections = {c.name for c in self._client.get_collections().collections}
        if self._collection not in collections:
            self._client.create_collection(
                collection_name=self._collection,
                vectors_config=qmodels.VectorParams(size=dim, distance=qmodels.Distance.COSINE),
            )
            # Create payload indexes for fast metadata filtering
            for field in ("status", "category", "audience", "doc_id"):
                self._client.create_payload_index(
                    collection_name=self._collection,
                    field_name=field,
                    field_schema=qmodels.PayloadSchemaType.KEYWORD,
                )

    def upsert_chunks(self, chunks: list[dict[str, Any]], vectors: list[list[float]]) -> None:
        if not chunks:
            return
        self.ensure_collection(len(vectors[0]))
        points = [
            qmodels.PointStruct(id=chunk["chunk_id"], vector=vec, payload=chunk)
            for chunk, vec in zip(chunks, vectors, strict=True)
        ]
        self._client.upsert(collection_name=self._collection, points=points, wait=True)

    def query(
        self,
        vector: list[float],
        k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        collections = {c.name for c in self._client.get_collections().collections}
        if self._collection not in collections:
            return []

        must_conditions: list[qmodels.Condition] = []
        if filters:
            for key, val in filters.items():
                if isinstance(val, (list, tuple, set)):
                    must_conditions.append(
                        qmodels.FieldCondition(key=key, match=qmodels.MatchAny(any=list(val)))
                    )
                else:
                    must_conditions.append(
                        qmodels.FieldCondition(key=key, match=qmodels.MatchValue(value=val))
                    )

        qfilter = qmodels.Filter(must=must_conditions) if must_conditions else None
        response = self._client.query_points(
            collection_name=self._collection,
            query=vector,
            limit=k,
            query_filter=qfilter,
            with_payload=True,
        )
        results: list[RetrievedChunk] = []
        for pt in response.points:
            p = pt.payload or {}
            results.append(
                RetrievedChunk(
                    chunk_id=str(pt.id),
                    doc_id=str(p.get("doc_id", "")),
                    title=str(p.get("title", "Unknown Document")),
                    category=str(p.get("category", "HR")),
                    audience=str(p.get("audience", "employee")),
                    version=str(p.get("version", "1.0")),
                    effective_date=p.get("effective_date"),
                    page_start=int(p.get("page_start", 1)),
                    page_end=int(p.get("page_end", 1)),
                    section=str(p.get("section", "General")),
                    text=str(p.get("text", "")),
                    score=float(pt.score),
                    sha256=str(p.get("sha256", "")),
                    status=str(p.get("status", "published")),
                )
            )
        return results

    def delete_by_doc(self, doc_id: str) -> None:
        collections = {c.name for c in self._client.get_collections().collections}
        if self._collection not in collections:
            return
        self._client.delete(
            collection_name=self._collection,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[qmodels.FieldCondition(key="doc_id", match=qmodels.MatchValue(value=doc_id))]
                )
            ),
            wait=True,
        )

    def health_check(self) -> bool:
        try:
            self._client.get_collections()
            return True
        except Exception:
            return False

    def collection_stats(self) -> dict[str, Any]:
        try:
            collections = {c.name for c in self._client.get_collections().collections}
            if self._collection not in collections:
                return {"collection": self._collection, "exists": False, "points_count": 0}
            info = self._client.get_collection(self._collection)
            vectors_cfg = getattr(getattr(info, "config", None), "params", None)
            vec_params = getattr(vectors_cfg, "vectors", None)
            return {
                "collection": self._collection,
                "exists": True,
                "points_count": int(getattr(info, "points_count", 0) or 0),
                "status": str(getattr(info, "status", "unknown")),
                "vector_size": getattr(vec_params, "size", None),
                "distance": str(getattr(vec_params, "distance", "COSINE")),
            }
        except Exception as exc:
            return {"collection": self._collection, "exists": False, "error": str(exc)}
