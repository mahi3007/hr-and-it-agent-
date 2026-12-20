"""Embedding adapter supporting Ollama (Docker local) and OpenAI."""

from __future__ import annotations

import httpx


class OllamaEmbeddingAdapter:
    def __init__(self, base_url: str, model: str, timeout: float = 60.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        client = self._get_client()
        # keep_alive keeps nomic-embed-text warm alongside the chat model (prevents reload thrashing)
        resp = await client.post(
            f"{self._base_url}/api/embed",
            json={"model": self._model, "input": texts, "keep_alive": "30m"},
        )
        resp.raise_for_status()
        data = resp.json()
        embeddings = data.get("embeddings")
        if isinstance(embeddings, list) and len(embeddings) == len(texts):
            return embeddings
        raise RuntimeError("Unexpected Ollama /api/embed response format.")

    async def embed_query(self, text: str) -> list[float]:
        vecs = await self.embed_texts([text])
        return vecs[0]


class OpenAIEmbeddingAdapter:
    def __init__(self, api_key: str, model: str = "text-embedding-3-small", base_url: str = "") -> None:
        from langchain_openai import OpenAIEmbeddings

        kwargs: dict = {"api_key": api_key, "model": model}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = OpenAIEmbeddings(**kwargs)

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return await self._client.aembed_documents(texts)

    async def embed_query(self, text: str) -> list[float]:
        return await self._client.aembed_query(text)
