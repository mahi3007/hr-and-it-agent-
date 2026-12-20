"""Prometheus metrics aligned with architecture §19."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

TTFT_MS = Histogram(
    "helpdesk_ttft_ms",
    "Time to first approved SSE token in milliseconds",
    buckets=(100, 250, 500, 1000, 2000, 3500, 5000, 10000, 30000),
)
TOTAL_MS = Histogram(
    "helpdesk_total_ms",
    "Total turn latency in milliseconds",
    buckets=(250, 500, 1000, 2500, 5000, 10000, 20000, 60000),
)
TOKENS_TOTAL = Counter(
    "helpdesk_tokens_total",
    "LLM tokens consumed",
    ["direction"],
)
GUARD_BLOCKS = Counter(
    "helpdesk_guard_blocks_total",
    "Requests blocked by guardrails",
    ["type"],
)
RETRACTIONS_TOTAL = Counter(
    "helpdesk_retractions_total",
    "Streamed responses retracted by late output validation",
)
ABSTENTIONS_TOTAL = Counter(
    "helpdesk_abstentions_total",
    "RAG abstentions (insufficient evidence)",
)
TOOL_CALLS = Counter(
    "helpdesk_tool_calls_total",
    "MCP tool calls",
    ["tool", "outcome"],
)
MONDAY_ERRORS = Counter(
    "helpdesk_monday_errors_total",
    "monday.com API errors",
    ["code"],
)
TICKET_PENDING_SYNC = Gauge(
    "helpdesk_ticket_pending_sync",
    "Number of tickets currently waiting to sync to monday.com",
)
SSE_DISCONNECTS = Counter(
    "helpdesk_sse_disconnects_total",
    "Client SSE stream disconnects",
)
