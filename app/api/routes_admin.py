"""Dedicated HR & IT Admin API router (`/api/v1/admin/*`).

Every endpoint strictly enforces `require_admin` (`hr_admin` or `it_admin`).
Regular employees receive HTTP 403 Forbidden.
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser, get_container, require_admin
from app.observability.langsmith_obs import get_langsmith_status

router = APIRouter(prefix="/admin", tags=["admin"])


class AdminTicketUpdateRequest(BaseModel):
    status: Literal["open", "in_progress", "resolved", "closed"]
    note: str | None = Field(default=None, max_length=500)


class AdminInviteCreateRequest(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    role: Literal["hr_admin", "it_admin"] = "it_admin"
    expires_hours: int = Field(default=24, ge=1, le=168)


class AdminRoleUpdateRequest(BaseModel):
    role: Literal["employee", "hr_admin", "it_admin"]


@router.get("/overview")
def admin_overview(
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    stats = container.repo.get_admin_overview_stats()
    qdrant_stats = container.vector_store.collection_stats()
    return {
        "stats": stats,
        "qdrant": qdrant_stats,
        "langsmith": get_langsmith_status(container.settings),
        "llm": {
            "provider": container.settings.llm_provider,
            "model": container.settings.llm_model,
        },
        "monday_configured": container.settings.monday_configured,
    }


@router.get("/users")
def admin_list_users(
    year: int = Query(default=2026, ge=2000, le=2100),
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    return {"items": container.repo.list_all_users_summary(year=year)}


@router.get("/tickets")
def admin_list_tickets(
    category: str | None = Query(default=None),
    ticket_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    return {
        "items": container.repo.list_all_tickets(
            category=category,
            status=ticket_status,
            limit=limit,
        )
    }


@router.post("/tickets/{ticket_id}/status")
def admin_update_ticket(
    ticket_id: str,
    body: AdminTicketUpdateRequest,
    admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    updated = container.repo.admin_update_ticket_status(
        ticket_id,
        new_status=body.status,
        note=body.note,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    container.repo.write_audit(
        "admin_ticket_updated",
        employee_id=admin.employee_id,
        detail={"ticket_id": ticket_id, "new_status": body.status},
    )
    return updated


@router.get("/audit-logs")
def admin_audit_logs(
    event_type: str | None = Query(default=None),
    employee_id: str | None = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    return {
        "items": container.repo.list_audit_logs_filtered(
            event_type=event_type,
            employee_id=employee_id,
            limit=limit,
        )
    }


@router.get("/vector-stats")
def admin_vector_stats(
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    return container.vector_store.collection_stats()


@router.delete("/documents/{doc_id}")
def admin_delete_document(
    doc_id: str,
    admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    doc = container.repo.delete_document_record(doc_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    container.vector_store.delete_by_doc(doc_id)
    container.repo.write_audit(
        "document_deleted",
        employee_id=admin.employee_id,
        detail={"doc_id": doc_id, "title": doc.get("title")},
    )
    return {"deleted": True, "doc_id": doc_id}


# ---------- One-time Admin Invites & Role Management ----------
@router.post("/invites", status_code=status.HTTP_201_CREATED)
def admin_create_invite(
    body: AdminInviteCreateRequest,
    admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please provide a valid work email address.",
        )
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    invite = container.repo.create_admin_invite(
        email=email,
        role=body.role,
        token_hash=token_hash,
        invited_by=admin.employee_id,
        expires_hours=body.expires_hours,
    )
    container.repo.write_audit(
        "admin_invite_created",
        employee_id=admin.employee_id,
        detail={"invite_id": invite["invite_id"], "role": body.role},
    )
    return {
        **invite,
        "invite_path": f"/admin/accept-invite?token={raw_token}",
        "token": raw_token,
    }


@router.get("/invites")
def admin_list_invites(
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    return {"items": container.repo.list_admin_invites()}


@router.post("/invites/{invite_id}/revoke")
def admin_revoke_invite(
    invite_id: str,
    admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    revoked = container.repo.revoke_admin_invite(invite_id)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending invite not found or already used/revoked.",
        )
    container.repo.write_audit(
        "admin_invite_revoked",
        employee_id=admin.employee_id,
        detail={"invite_id": invite_id},
    )
    return revoked


@router.post("/users/{employee_id}/role")
def admin_update_user_role(
    employee_id: str,
    body: AdminRoleUpdateRequest,
    admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    if employee_id.upper() == admin.employee_id.upper() and body.role == "employee":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own admin privileges.",
        )
    updated = container.repo.update_employee_role(employee_id, body.role)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
    container.repo.write_audit(
        "admin_role_updated",
        employee_id=admin.employee_id,
        detail={"target_employee_id": updated["employee_id"], "new_role": body.role},
    )
    return updated
