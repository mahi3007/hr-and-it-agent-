"""UI convenience read routes scoped strictly to the authenticated employee."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import AuthenticatedUser, get_container, get_current_user

router = APIRouter(prefix="/employees", tags=["employees"])


@router.get("/me")
def get_me(user: AuthenticatedUser = Depends(get_current_user), container=Depends(get_container)):
    profile = container.ro_repo.get_my_profile(user.employee_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee profile not found.")
    return profile


@router.get("/me/leave-balance")
def get_my_leave_balance(
    year: int = Query(default=2026, ge=2000, le=2100),
    user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    balances = container.ro_repo.get_my_leave_balance(user.employee_id, year=year)
    if not balances:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No leave balance found for year.")
    return {"year": year, "balances": balances}


@router.get("/me/leave-history")
def get_my_leave_history(
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    limit: int = Query(default=20, ge=1, le=50),
    user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    items = container.ro_repo.get_my_leave_history(
        user.employee_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )
    return {"items": items}
