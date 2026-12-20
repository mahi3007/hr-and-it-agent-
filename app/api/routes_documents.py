"""Knowledge Base document routes (HR admin ingest/quarantine/publish + employee browse)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.api.deps import AuthenticatedUser, get_container, get_current_user, require_admin
from app.rag.ingest import DocumentInjectionError
from app.rag.parse import DocumentParseError

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("")
def list_documents(
    category: str | None = Query(default=None),
    include_all_statuses: bool = Query(default=False),
    user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    doc_status = None if (include_all_statuses and user.is_admin) else "published"
    docs = container.repo.list_documents(
        status=doc_status,
        category=category,
        include_admin=user.is_admin,
    )
    return {"items": docs}


@router.post("/ingest", status_code=status.HTTP_202_ACCEPTED)
async def ingest_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    category: str = Form(...),
    version: str = Form(default="1.0"),
    effective_date: str | None = Form(default=None),
    audience: str = Form(default="employee"),
    user: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    data = await file.read()
    try:
        outcome = await container.ingestion_service.ingest_bytes(
            data,
            filename=file.filename or "policy.pdf",
            title=title,
            category=category,
            version=version,
            effective_date=effective_date or None,
            audience=audience,
            uploaded_by=user.employee_id,
            auto_publish=False,
        )
    except DocumentInjectionError as exc:
        container.repo.write_audit(
            "document_rejected_injection",
            employee_id=user.employee_id,
            detail={"title": title, "reason": str(exc)},
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except DocumentParseError as exc:
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)) from exc

    container.repo.write_audit(
        "document_ingested",
        employee_id=user.employee_id,
        detail={"doc_id": outcome.doc_id, "status": outcome.status, "chunks": outcome.chunks},
    )
    return {
        "doc_id": outcome.doc_id,
        "status": outcome.status,
        "chunks": outcome.chunks,
        "skipped_duplicate": outcome.skipped_duplicate,
    }


@router.post("/{doc_id}/publish")
async def publish_document(
    doc_id: str,
    user: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    try:
        outcome = await container.ingestion_service.publish_document(doc_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    container.repo.write_audit(
        "document_published",
        employee_id=user.employee_id,
        detail={"doc_id": doc_id, "chunks": outcome.chunks},
    )
    return {
        "doc_id": outcome.doc_id,
        "status": outcome.status,
        "chunks": outcome.chunks,
        "superseded_docs": outcome.superseded_docs or [],
    }


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    _admin: AuthenticatedUser = Depends(require_admin),
    container=Depends(get_container),
):
    return {"items": container.repo.list_audit_logs(limit=limit)}
