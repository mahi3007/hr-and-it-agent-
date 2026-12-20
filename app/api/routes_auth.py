"""Authentication routes: POST /auth/login, POST /auth/logout, GET /auth/me."""

from __future__ import annotations

import hashlib
from typing import Literal

import bcrypt
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser, get_container, get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    employee_id: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=1, max_length=128)


class SignupRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    work_email: str = Field(min_length=5, max_length=160)
    department_id: Literal["ENG", "HR", "IT"] = "ENG"
    designation: str = Field(default="Employee", max_length=80)
    work_location: str = Field(default="Hyderabad", max_length=80)
    password: str = Field(min_length=8, max_length=128)


class AdminAcceptInviteRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    work_location: str = Field(default="Hyderabad", max_length=80)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    employee_id: str
    name: str
    department: str
    roles: list[str]


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, container=Depends(get_container)):
    identifier = body.employee_id.strip()
    record = container.repo.get_login_record(identifier)
    # Uniform 401 message prevents user enumeration
    if not record or not record.get("active") or not record.get("password_hash"):
        container.repo.write_audit(
            "login_failed",
            request_id=getattr(request.state, "request_id", None),
            employee_id=identifier[:10].upper(),
            detail={"reason": "invalid_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid employee ID/email or password.",
        )

    emp_id = str(record["employee_id"])
    pw_ok = bcrypt.checkpw(body.password.encode("utf-8"), record["password_hash"].encode("utf-8"))
    if not pw_ok:
        container.repo.write_audit(
            "login_failed",
            request_id=getattr(request.state, "request_id", None),
            employee_id=emp_id,
            detail={"reason": "bad_password"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid employee ID/email or password.",
        )

    role = str(record.get("role", "employee"))
    if role == "hr_admin":
        roles = ["employee", "hr_admin"]
    elif role == "it_admin":
        roles = ["employee", "it_admin"]
    else:
        roles = ["employee"]
    token, expires_in = container.identity.create_access_token(emp_id, str(record["name"]), roles)
    container.repo.update_last_login(emp_id)
    container.repo.write_audit(
        "login_success",
        request_id=getattr(request.state, "request_id", None),
        employee_id=emp_id,
        detail={"roles": roles},
    )
    return LoginResponse(
        access_token=token,
        expires_in=expires_in,
        employee_id=emp_id,
        name=str(record["name"]),
        department=str(record["department"]),
        roles=roles,
    )


def _perform_signup(
    *,
    name: str,
    work_email: str,
    department_id: str,
    designation: str,
    work_location: str,
    password: str,
    role: str,
    request: Request,
    container,
) -> LoginResponse:
    pw_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    try:
        rec = container.repo.register_employee(
            name=name.strip(),
            work_email=work_email.strip().lower(),
            department_id=department_id,
            designation=designation.strip() or "Employee",
            role=role,
            password_hash=pw_hash,
            work_location=work_location.strip() or "Hyderabad",
        )
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this work email already exists.",
        ) from exc

    emp_id = str(rec["employee_id"])
    roles = ["employee", role] if role in ("hr_admin", "it_admin") else ["employee"]
    token, expires_in = container.identity.create_access_token(emp_id, str(rec["name"]), roles)
    container.repo.write_audit(
        "signup_success",
        request_id=getattr(request.state, "request_id", None),
        employee_id=emp_id,
        detail={"role": role},
    )
    return LoginResponse(
        access_token=token,
        expires_in=expires_in,
        employee_id=emp_id,
        name=str(rec["name"]),
        department=str(rec["department"]),
        roles=roles,
    )


@router.post("/signup", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def signup(body: SignupRequest, request: Request, container=Depends(get_container)):
    return _perform_signup(
        name=body.name,
        work_email=body.work_email,
        department_id=body.department_id,
        designation=body.designation,
        work_location=body.work_location,
        password=body.password,
        role="employee",
        request=request,
        container=container,
    )


@router.post("/admin-signup")
def admin_signup_disabled():
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Public admin signup is disabled. Ask an existing administrator for a one-time invite link.",
    )


def _lookup_valid_invite(token: str, container) -> dict:
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    inv = container.repo.get_admin_invite_by_hash(token_hash)
    if not inv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid admin invite link.",
        )
    if inv.get("used_at"):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This admin invite link has already been used.",
        )
    if inv.get("revoked_at"):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This admin invite link has been revoked.",
        )
    if inv.get("expired"):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This admin invite link has expired.",
        )
    return inv


@router.get("/invite/{token}")
def verify_admin_invite(token: str, container=Depends(get_container)):
    inv = _lookup_valid_invite(token, container)
    return {
        "email": inv["email"],
        "role": inv["role"],
        "expires_at": inv["expires_at"],
    }


@router.post("/accept-invite", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def accept_admin_invite(
    body: AdminAcceptInviteRequest,
    request: Request,
    container=Depends(get_container),
):
    inv = _lookup_valid_invite(body.token, container)
    if container.repo.get_login_record(str(inv["email"])):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this work email already exists. Ask an admin to update your role instead.",
        )
    role = str(inv["role"])
    dept_id = "HR" if role == "hr_admin" else "IT"
    desig = "HR Administrator" if role == "hr_admin" else "IT Administrator"

    # Atomically claim the invite before creating the account
    if not container.repo.mark_admin_invite_used(str(inv["invite_id"])):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This invite link is no longer valid.",
        )

    res = _perform_signup(
        name=body.name,
        work_email=str(inv["email"]),
        department_id=dept_id,
        designation=desig,
        work_location=body.work_location,
        password=body.password,
        role=role,
        request=request,
        container=container,
    )
    container.repo.write_audit(
        "admin_invite_accepted",
        request_id=getattr(request.state, "request_id", None),
        employee_id=res.employee_id,
        detail={"invite_id": str(inv["invite_id"]), "role": role},
    )
    return res


@router.get("/guardrail-summary")
def guardrail_summary(
    _user: AuthenticatedUser = Depends(get_current_user),
    container=Depends(get_container),
):
    return container.repo.get_guardrail_summary()


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(user: AuthenticatedUser = Depends(get_current_user), container=Depends(get_container)):
    container.repo.write_audit("logout", employee_id=user.employee_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me")
def me(user: AuthenticatedUser = Depends(get_current_user)):
    return {
        "employee_id": user.employee_id,
        "name": user.name,
        "roles": user.roles,
    }
