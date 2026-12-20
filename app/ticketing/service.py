"""TicketService: draft -> explicit confirmation -> idempotent create -> Postgres mirror."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.db.repositories import AppRepository
from app.observability.logging import get_logger
from app.observability.metrics import TICKET_PENDING_SYNC
from app.ports import TicketCreateRequest, TicketPort
from app.ticketing.monday_adapter import MondayAPIError

logger = get_logger("ticket_service")


def compute_draft_hash(employee_id: str, category: str, summary: str, description: str, priority: str) -> str:
    payload = json.dumps(
        {
            "employee_id": employee_id,
            "category": category,
            "summary": summary.strip(),
            "description": description.strip(),
            "priority": priority,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_idempotency_key(employee_id: str, draft_hash: str) -> str:
    return hashlib.sha256(f"{employee_id}||{draft_hash}".encode("utf-8")).hexdigest()


class TicketDraftError(ValueError):
    """Raised on invalid, expired, or unauthorized ticket drafts."""


class TicketService:
    def __init__(
        self,
        repo: AppRepository,
        monday: TicketPort,
        *,
        draft_ttl_minutes: int = 15,
        daily_limit: int = 10,
    ) -> None:
        self._repo = repo
        self._monday = monday
        self._draft_ttl_minutes = draft_ttl_minutes
        self._daily_limit = daily_limit

    def create_draft(
        self,
        *,
        employee_id: str,
        category: Literal["IT", "HR"],
        summary: str,
        description: str,
        priority: Literal["low", "normal", "high"] = "normal",
    ) -> dict[str, Any]:
        cat: Literal["IT", "HR"] = "HR" if category.upper() == "HR" else "IT"
        prio: Literal["low", "normal", "high"] = priority.lower() if priority.lower() in {"low", "normal", "high"} else "normal"
        clean_summary = summary.strip()[:200] or "Support Request"
        clean_desc = description.strip() or clean_summary
        draft_hash = compute_draft_hash(employee_id, cat, clean_summary, clean_desc, prio)
        expires_at = datetime.now(UTC) + timedelta(minutes=self._draft_ttl_minutes)

        draft = self._repo.create_ticket_draft(
            employee_id=employee_id,
            category=cat,
            summary=clean_summary,
            description=clean_desc,
            priority=prio,
            draft_hash=draft_hash,
            expires_at=expires_at,
        )
        self._repo.write_audit(
            "ticket_draft_created",
            employee_id=employee_id,
            detail={"draft_id": draft["draft_id"], "category": cat, "priority": prio},
        )
        return draft

    def cancel_draft(self, draft_id: str, employee_id: str) -> bool:
        draft = self._repo.get_ticket_draft(draft_id, employee_id)
        if not draft:
            return False
        if draft["state"] == "pending":
            self._repo.update_draft_state(draft_id, employee_id, "cancelled")
            self._repo.write_audit(
                "ticket_draft_cancelled",
                employee_id=employee_id,
                detail={"draft_id": draft_id},
            )
        return True

    async def create_confirmed(
        self,
        draft_id: str,
        employee_id: str,
        *,
        expected_hash: str | None = None,
        note: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Confirm draft and create ticket idempotently.

        Returns (ticket_dict, was_newly_created).
        Never fabricates fake monday.com IDs when unconfigured or unreachable.
        """
        draft = self._repo.get_ticket_draft(draft_id, employee_id)
        if not draft:
            raise TicketDraftError("Ticket draft not found.")

        if expected_hash and draft["draft_hash"] != expected_hash:
            raise TicketDraftError("Ticket draft integrity check failed.")

        # Idempotent retry path: if already confirmed, return existing ticket record
        idem_key = compute_idempotency_key(employee_id, draft["draft_hash"])
        existing = self._repo.get_ticket_by_idempotency_key(employee_id, idem_key)
        if existing and existing.get("monday_item_id"):
            return existing, False
        if draft["state"] == "confirmed" and existing:
            return existing, False
        if draft["state"] == "cancelled":
            raise TicketDraftError("Ticket draft was cancelled.")

        expires_raw = draft["expires_at"]
        expires_dt = datetime.fromisoformat(expires_raw) if isinstance(expires_raw, str) else expires_raw
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=UTC)
        if draft["state"] == "pending" and datetime.now(UTC) > expires_dt:
            self._repo.update_draft_state(draft_id, employee_id, "expired")
            raise TicketDraftError("Ticket draft has expired. Please request a new ticket.")

        if self._repo.count_tickets_today(employee_id) >= self._daily_limit and not existing:
            raise PermissionError(f"Daily ticket limit ({self._daily_limit}) reached.")

        description = draft["description"]
        if note and note.strip():
            description = f"{description}\n\nAdditional note: {note.strip()}"

        # Insert local mirror row first (UNIQUE idempotency_key prevents duplicates)
        ticket = existing or self._repo.create_ticket_record(
            employee_id=employee_id,
            category=draft["category"],
            summary=draft["summary"],
            description=description,
            priority=draft["priority"],
            idempotency_key=idem_key,
            status="creating",
        )
        self._repo.update_draft_state(draft_id, employee_id, "confirmed")

        if ticket.get("monday_item_id"):
            return ticket, False

        # Look up employee profile fields for monday.com columns (never from chat text)
        emp = self._repo.get_login_record(employee_id) or {}
        req = TicketCreateRequest(
            employee_id=employee_id,
            work_email=str(emp.get("work_email") or ""),
            department=str(emp.get("department") or draft["category"]),
            category=draft["category"],
            summary=draft["summary"],
            description=description,
            priority=draft["priority"],
            idempotency_key=idem_key,
        )

        # If monday.com is not configured, save honestly as pending_sync (zero fake IDs!)
        if not self._monday.is_configured:
            updated = self._repo.update_ticket_sync(
                ticket["ticket_id"],
                employee_id,
                status="pending_sync",
                sync_note="Saved locally as pending_sync (configure MONDAY_API_TOKEN and MONDAY_BOARD_ID to sync to monday.com).",
            )
            TICKET_PENDING_SYNC.set(self._repo.count_pending_sync_tickets())
            self._repo.write_audit(
                "ticket_saved_pending_sync",
                employee_id=employee_id,
                detail={"ticket_id": ticket["ticket_id"], "reason": "monday_not_configured"},
            )
            return (updated or ticket), True

        # Crash recovery: check if remote item already exists for this idempotency key
        remote = await self._monday.find_by_idempotency_key(idem_key)
        try:
            if remote is None:
                remote = await self._monday.create_ticket(req)
            updated = self._repo.update_ticket_sync(
                ticket["ticket_id"],
                employee_id,
                status=remote.status,
                monday_item_id=remote.monday_item_id,
                monday_url=remote.monday_url,
                sync_note="Synced to monday.com.",
            )
            TICKET_PENDING_SYNC.set(self._repo.count_pending_sync_tickets())
            self._repo.write_audit(
                "ticket_created_monday",
                employee_id=employee_id,
                detail={"ticket_id": ticket["ticket_id"], "monday_item_id": remote.monday_item_id},
            )
            return (updated or ticket), True
        except MondayAPIError as exc:
            logger.error("ticket_monday_create_failed", code=exc.code, error=str(exc))
            updated = self._repo.update_ticket_sync(
                ticket["ticket_id"],
                employee_id,
                status="pending_sync" if exc.retryable else "failed",
                sync_note=f"monday.com sync deferred ({exc.code}). Will retry automatically." if exc.retryable else f"monday.com error: {exc}",
                increment_retry=True,
            )
            TICKET_PENDING_SYNC.set(self._repo.count_pending_sync_tickets())
            self._repo.write_audit(
                "ticket_monday_failed",
                employee_id=employee_id,
                detail={"ticket_id": ticket["ticket_id"], "code": exc.code},
            )
            return (updated or ticket), True

    async def refresh_status(self, ticket_ref: str, employee_id: str) -> dict[str, Any] | None:
        ticket = self._repo.get_ticket_for_employee(ticket_ref, employee_id)
        if not ticket:
            return None
        monday_item_id = ticket.get("monday_item_id")
        if not monday_item_id or not self._monday.is_configured:
            return {**ticket, "source": "cache", "stale": not bool(monday_item_id)}
        try:
            remote = await self._monday.get_ticket_status(str(monday_item_id))
            if remote:
                updated = self._repo.update_ticket_sync(
                    ticket["ticket_id"],
                    employee_id,
                    status=remote.status,
                    monday_url=remote.monday_url,
                    sync_note="Refreshed from monday.com.",
                )
                return {**(updated or ticket), "source": "monday", "stale": False}
        except MondayAPIError as exc:
            logger.warning("ticket_status_refresh_failed", code=exc.code, error=str(exc))
        return {**ticket, "source": "cache", "stale": True}

    async def retry_pending_sync(self, limit: int = 10) -> int:
        if not self._monday.is_configured:
            return 0
        pending = self._repo.list_pending_sync_tickets(limit=limit)
        synced = 0
        for row in pending:
            req = TicketCreateRequest(
                employee_id=row["employee_id"],
                work_email=str(row.get("work_email") or ""),
                department=str(row.get("department") or row["category"]),
                category=row["category"],
                summary=row["summary"],
                description=row["description"],
                priority=row["priority"],
                idempotency_key=row["idempotency_key"],
            )
            try:
                remote = await self._monday.find_by_idempotency_key(row["idempotency_key"])
                if remote is None:
                    remote = await self._monday.create_ticket(req)
                self._repo.update_ticket_sync(
                    row["ticket_id"],
                    row["employee_id"],
                    status=remote.status,
                    monday_item_id=remote.monday_item_id,
                    monday_url=remote.monday_url,
                    sync_note="Synced by background retry worker.",
                )
                synced += 1
            except MondayAPIError as exc:
                self._repo.update_ticket_sync(
                    row["ticket_id"],
                    row["employee_id"],
                    status="pending_sync",
                    sync_note=f"Retry deferred ({exc.code}).",
                    increment_retry=True,
                )
        TICKET_PENDING_SYNC.set(self._repo.count_pending_sync_tickets())
        return synced
