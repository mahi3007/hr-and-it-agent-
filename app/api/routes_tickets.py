"""Ticket management routes: confirm/cancel drafts, list tickets, refresh status."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser, enforce_rate_limit, get_container, get_current_user
from app.ticketing.service import TicketDraftError

router = APIRouter(prefix="/tickets", tags=["tickets"])


class ConfirmTicketRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


@router.post("/drafts/{draft_id}/confirm")
async def confirm_ticket_draft(
    draft_id: str,
    body: ConfirmTicketRequest | None = None,
    user: AuthenticatedUser = Depends(enforce_rate_limit),
    container=Depends(get_container),
):
    try:
        ticket, created = await container.ticket_service.create_confirmed(
            draft_id,
            user.employee_id,
            note=body.note if body else None,
        )
    except TicketDraftError as exc:
        msg = str(exc).lower()
        code = status.HTTP_404_NOT_FOUND if "not found" in msg else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    http_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    if ticket.get("status") == "pending_sync":
        http_status = status.HTTP_202_ACCEPTED
    return Response(
        status_code=http_status,
        media_type="application/json",
        content=__import__("json").dumps(
            {
                "ticket_id": ticket["ticket_id"],
                "monday_item_id": ticket.get("monday_item_id"),
                "url": ticket.get("monday_url"),
                "status": ticket["status"],
                "summary": ticket["summary"],
                "sync_note": ticket.get("sync_note"),
                "created": created,
            },
            default=str,
        ),
    )


@router.post("/drafts/{draft_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
def cancel_ticket_draft(
    draft_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    ok = container.ticket_service.cancel_draft(draft_id, user.employee_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket draft not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("")
def list_tickets(
    limit: int = Query(default=20, ge=1, le=50),
    user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    items = container.ro_repo.get_my_ticket_history(user.employee_id, limit=limit)
    return {"items": items}


@router.get("/{ticket_id}/status")
async def get_ticket_status(
    ticket_id: str,
    refresh: bool = Query(default=True),
    user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    if refresh:
        ticket = await container.ticket_service.refresh_status(ticket_id, user.employee_id)
    else:
        rows = container.ro_repo.get_ticket_status(user.employee_id, ticket_ref=ticket_id)
        ticket = {**rows[0], "source": "cache", "stale": False} if rows else None

    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    return {
        "ticket_id": ticket["ticket_id"],
        "monday_item_id": ticket.get("monday_item_id"),
        "status": ticket["status"],
        "url": ticket.get("monday_url"),
        "sync_note": ticket.get("sync_note"),
        "updated_at": ticket.get("updated_at"),
        "source": ticket.get("source", "cache"),
        "stale": bool(ticket.get("stale")),
    }
