"""Direct monday.com GraphQL API adapter implementing TicketPort.

Features:
- Pinned API-Version header
- Strict connect/read timeouts (3s / 10s)
- Exponential backoff with jitter on 429/5xx respecting Retry-After
- Simple circuit breaker
- Never fabricates fake item IDs when credentials are missing or API fails
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from typing import Any

import httpx

from app.observability.logging import get_logger
from app.observability.metrics import MONDAY_ERRORS
from app.ports import TicketCreateRequest, TicketRemoteResult

logger = get_logger("monday_adapter")


class MondayAPIError(RuntimeError):
    """Typed error raised when monday.com returns an error or circuit is open."""

    def __init__(self, message: str, *, code: str = "api_error", retryable: bool = True) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5, reset_seconds: float = 60.0) -> None:
        self._failure_threshold = failure_threshold
        self._reset_seconds = reset_seconds
        self._failures = 0
        self._opened_at: float | None = None

    def allow(self) -> bool:
        if self._opened_at is None:
            return True
        if (time.monotonic() - self._opened_at) >= self._reset_seconds:
            self._opened_at = None
            self._failures = 0
            return True
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._failure_threshold:
            self._opened_at = time.monotonic()


def _normalize_status(label: str | None) -> str:
    raw = (label or "").strip().lower()
    if any(k in raw for k in ("done", "resolved", "complete")):
        return "resolved"
    if "closed" in raw:
        return "closed"
    if any(k in raw for k in ("progress", "working", "assigned")):
        return "in_progress"
    return "open"


class MondayAdapter:
    def __init__(
        self,
        *,
        api_token: str,
        board_id: str,
        api_version: str = "2025-01",
        api_url: str = "https://api.monday.com/v2",
        account_slug: str = "",
        column_map: dict[str, str] | None = None,
        max_retries: int = 3,
    ) -> None:
        self._api_token = api_token.strip()
        self._board_id = board_id.strip()
        self._api_version = api_version
        self._api_url = api_url
        self._account_slug = account_slug.strip()
        self._columns = column_map or {
            "employee_id": "employee_id",
            "email": "email",
            "department": "department",
            "category": "category",
            "description": "description",
            "priority": "priority",
            "status": "status",
            "source": "source",
            "idempotency_key": "idempotency_key",
        }
        self._max_retries = max_retries
        self._breaker = CircuitBreaker()

    @property
    def is_configured(self) -> bool:
        return bool(self._api_token and self._board_id)

    def _build_item_url(self, item_id: str) -> str:
        if self._account_slug:
            return f"https://{self._account_slug}.monday.com/boards/{self._board_id}/pulses/{item_id}"
        return f"https://view.monday.com/boards/{self._board_id}/pulses/{item_id}"

    async def _graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.is_configured:
            raise MondayAPIError(
                "monday.com integration is not configured (missing MONDAY_API_TOKEN or MONDAY_BOARD_ID).",
                code="not_configured",
                retryable=True,
            )
        if not self._breaker.allow():
            MONDAY_ERRORS.labels(code="circuit_open").inc()
            raise MondayAPIError("monday.com circuit breaker is open.", code="circuit_open", retryable=True)

        headers = {
            "Authorization": self._api_token,
            "Content-Type": "application/json",
            "API-Version": self._api_version,
        }
        timeout = httpx.Timeout(connect=3.0, read=10.0, write=10.0, pool=5.0)
        payload = {"query": query, "variables": variables or {}}

        last_exc: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(self._max_retries):
                try:
                    resp = await client.post(self._api_url, headers=headers, json=payload)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        code = str(resp.status_code)
                        MONDAY_ERRORS.labels(code=code).inc()
                        retry_after = float(resp.headers.get("Retry-After", "0") or "0")
                        delay = max(retry_after, (0.5 * (2**attempt)) + random.uniform(0.05, 0.25))
                        if attempt < self._max_retries - 1:
                            await asyncio.sleep(min(delay, 10.0))
                            continue
                        self._breaker.record_failure()
                        raise MondayAPIError(f"monday.com HTTP {resp.status_code}", code=code, retryable=True)

                    if resp.status_code in (401, 403):
                        MONDAY_ERRORS.labels(code=str(resp.status_code)).inc()
                        self._breaker.record_failure()
                        raise MondayAPIError(
                            f"monday.com authentication failed (HTTP {resp.status_code}).",
                            code="auth_error",
                            retryable=False,
                        )

                    resp.raise_for_status()
                    body = resp.json()
                    if body.get("errors"):
                        err_msg = body["errors"][0].get("message", "GraphQL error")
                        MONDAY_ERRORS.labels(code="graphql_error").inc()
                        raise MondayAPIError(err_msg, code="graphql_error", retryable=False)

                    self._breaker.record_success()
                    return body.get("data") or {}
                except MondayAPIError:
                    raise
                except httpx.RequestError as exc:
                    last_exc = exc
                    MONDAY_ERRORS.labels(code="network_error").inc()
                    if attempt < self._max_retries - 1:
                        await asyncio.sleep((0.4 * (2**attempt)) + random.uniform(0.05, 0.2))
                        continue
                    self._breaker.record_failure()
        raise MondayAPIError(f"monday.com request failed: {last_exc}", code="network_error", retryable=True)

    async def find_by_idempotency_key(self, idempotency_key: str) -> TicketRemoteResult | None:
        if not self.is_configured:
            return None
        query = """
        query ($board_id: ID!, $column_id: String!, $value: String!) {
          items_page_by_column_values(
            limit: 1,
            board_id: $board_id,
            columns: [{ column_id: $column_id, column_values: [$value] }]
          ) {
            items {
              id
              url
              column_values { id text }
            }
          }
        }
        """
        try:
            data = await self._graphql(
                query,
                {
                    "board_id": str(self._board_id),
                    "column_id": self._columns["idempotency_key"],
                    "value": idempotency_key,
                },
            )
        except MondayAPIError as exc:
            logger.warning("monday_idempotency_lookup_skipped", code=exc.code, error=str(exc))
            return None

        items = ((data.get("items_page_by_column_values") or {}).get("items")) or []
        if not items:
            return None
        item = items[0]
        item_id = str(item["id"])
        status_text = self._extract_status(item.get("column_values") or [])
        url = item.get("url") or self._build_item_url(item_id)
        return TicketRemoteResult(monday_item_id=item_id, monday_url=url, status=_normalize_status(status_text))

    async def create_ticket(self, req: TicketCreateRequest) -> TicketRemoteResult:
        col_values: dict[str, Any] = {}
        if self._columns.get("employee_id"):
            col_values[self._columns["employee_id"]] = req.employee_id
        if self._columns.get("department"):
            col_values[self._columns["department"]] = req.department
        if self._columns.get("category"):
            col_values[self._columns["category"]] = req.category
        if self._columns.get("description"):
            col_values[self._columns["description"]] = {"text": req.description} if "long_text" in self._columns["description"] else req.description
        if self._columns.get("priority"):
            col_values[self._columns["priority"]] = {"label": req.priority.capitalize()}
        if self._columns.get("source"):
            col_values[self._columns["source"]] = "helpdesk-agent"
        if self._columns.get("idempotency_key"):
            col_values[self._columns["idempotency_key"]] = req.idempotency_key
        if req.work_email and self._columns.get("email") and self._columns["email"] != "email":
            col_values[self._columns["email"]] = {"email": req.work_email, "text": req.work_email}

        mutation = """
        mutation ($board_id: ID!, $item_name: String!, $column_values: JSON!) {
          create_item(
            board_id: $board_id,
            item_name: $item_name,
            column_values: $column_values,
            create_labels_if_missing: true
          ) {
            id
            url
          }
        }
        """
        data = await self._graphql(
            mutation,
            {
                "board_id": str(self._board_id),
                "item_name": req.summary[:200],
                "column_values": json.dumps(col_values),
            },
        )
        item = data.get("create_item") or {}
        item_id = str(item.get("id") or "")
        if not item_id:
            raise MondayAPIError("monday.com did not return an item ID.", code="empty_response", retryable=True)
        url = item.get("url") or self._build_item_url(item_id)
        return TicketRemoteResult(monday_item_id=item_id, monday_url=url, status="open")

    async def get_ticket_status(self, monday_item_id: str) -> TicketRemoteResult | None:
        if not self.is_configured:
            return None
        query = """
        query ($ids: [ID!]) {
          items(ids: $ids) {
            id
            url
            column_values { id text }
          }
        }
        """
        data = await self._graphql(query, {"ids": [str(monday_item_id)]})
        items = data.get("items") or []
        if not items:
            return None
        item = items[0]
        item_id = str(item["id"])
        status_text = self._extract_status(item.get("column_values") or [])
        url = item.get("url") or self._build_item_url(item_id)
        return TicketRemoteResult(monday_item_id=item_id, monday_url=url, status=_normalize_status(status_text))

    def _extract_status(self, column_values: list[dict[str, Any]]) -> str | None:
        status_col = self._columns["status"]
        for cv in column_values:
            if cv.get("id") == status_col:
                return cv.get("text")
        return None
