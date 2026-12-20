"""Ports (Protocol interfaces) enforcing clean dependency boundaries."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class StreamToken:
    text: str = ""
    is_final: bool = False
    usage: dict[str, int] = field(default_factory=dict)
    llm_first_token_ms: float | None = None


@dataclass
class RetrievedChunk:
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
    score: float
    sha256: str = ""
    status: str = "published"


@dataclass
class TicketCreateRequest:
    employee_id: str
    work_email: str
    department: str
    category: Literal["IT", "HR"]
    summary: str
    description: str
    priority: Literal["low", "normal", "high"]
    idempotency_key: str


@dataclass
class TicketRemoteResult:
    monday_item_id: str
    monday_url: str
    status: str = "open"


@dataclass
class TranscriptionResult:
    transcript: str
    language: str
    duration_s: float


class LLMPort(Protocol):
    """Chat LLM port supporting structured output, tool calling, and real token streaming."""

    async def structured(
        self,
        schema: type[T],
        system_prompt: str,
        user_prompt: str,
    ) -> T: ...

    async def astream_text(
        self,
        system_prompt: str,
        user_prompt: str,
        messages: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[StreamToken]: ...

    async def invoke_with_tools(
        self,
        system_prompt: str,
        user_prompt: str,
        tool_schemas: list[dict[str, Any]],
    ) -> list[dict[str, Any]]: ...


class EmbeddingPort(Protocol):
    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class VectorStorePort(Protocol):
    def ensure_collection(self, dim: int) -> None: ...

    def upsert_chunks(self, chunks: list[dict[str, Any]], vectors: list[list[float]]) -> None: ...

    def query(
        self,
        vector: list[float],
        k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]: ...

    def delete_by_doc(self, doc_id: str) -> None: ...

    def health_check(self) -> bool: ...


class EmployeeDataPort(Protocol):
    """Identity-bound read-only access to employee data via MCP server."""

    async def call_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        employee_id: str,
        roles: list[str],
    ) -> dict[str, Any]: ...


class TicketPort(Protocol):
    """External ticket management system port (monday.com GraphQL)."""

    @property
    def is_configured(self) -> bool: ...

    async def find_by_idempotency_key(self, idempotency_key: str) -> TicketRemoteResult | None: ...

    async def create_ticket(self, req: TicketCreateRequest) -> TicketRemoteResult: ...

    async def get_ticket_status(self, monday_item_id: str) -> TicketRemoteResult | None: ...


class SpeechPort(Protocol):
    async def transcribe(self, audio_bytes: bytes, filename: str, content_type: str) -> TranscriptionResult: ...

    async def synthesize(self, text: str, voice: str | None = None) -> bytes: ...


class IdentityPort(Protocol):
    def create_access_token(self, employee_id: str, name: str, roles: list[str]) -> tuple[str, int]: ...

    def verify_access_token(self, token: str) -> dict[str, Any]: ...

    def mint_mcp_token(self, employee_id: str, roles: list[str], ttl_seconds: int = 60) -> str: ...
