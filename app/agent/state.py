"""LangGraph AgentState schema matching hr-it-helpdesk-architecture.md §6.1."""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal

from typing_extensions import TypedDict


class AgentState(TypedDict, total=False):
    # Identity — set strictly by API from verified JWT, NEVER by the LLM
    request_id: str
    thread_id: str
    employee_id: str
    roles: list[str]

    # Input
    input_mode: Literal["text", "voice"]
    raw_input: str
    clean_input: str

    # Guard & routing
    guard: dict[str, Any]
    domain: Literal["hr", "it", "other"]
    intent: Literal[
        "policy_qa",
        "personal_data",
        "ticket_create",
        "ticket_status",
        "troubleshoot",
        "chitchat_refuse",
    ]
    route_trace: list[str]
    awaiting_ticket_details: bool
    pending_ticket_category: str | None
    last_user_query: str
    last_domain: str
    chat_history: list[dict[str, str]]

    # RAG retrieval
    chunks: list[dict[str, Any]]
    source_map: dict[str, dict[str, Any]]
    context_text: str
    retrieval_ok: bool
    top_score: float

    # MCP Tools
    pending_calls: list[dict[str, Any]]
    tool_calls: Annotated[list[dict[str, Any]], operator.add]
    tool_results: Annotated[list[dict[str, Any]], operator.add]
    tool_iterations: int

    # Ticketing
    ticket_draft: dict[str, Any] | None
    ticket_confirmed: bool
    ticket: dict[str, Any] | None

    # Generation & validation
    answer_raw: str
    answer_approved: str
    citations: list[dict[str, Any]]
    validated: bool
    retracted: bool
    retraction_reason: str | None
    redacted_entities: list[str]
    origin: Literal["llm", "application"]
    pending_action: dict[str, Any] | None
    offer_ticket: bool

    # Telemetry
    usage: dict[str, Any]
    timings: dict[str, float]
