"""Identity-bound read-only MCP tools querying safe PostgreSQL views only.

CRITICAL: NONE of these tools accept an `employee_id` parameter.
The authenticated caller identity is injected exclusively from the verified
per-request JWT via `current_identity_var`.
"""

from __future__ import annotations

import contextvars
from typing import Any

from app.db.repositories import ReadOnlyEmployeeRepository

# Populated by the JWT verification middleware per HTTP request
current_identity_var: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "current_mcp_identity", default=None
)


def _require_employee_id() -> str:
    ident = current_identity_var.get()
    if not ident or not ident.get("employee_id"):
        raise PermissionError("Missing verified employee identity for MCP tool execution.")
    return str(ident["employee_id"])


def register_tools(mcp: Any, repo: ReadOnlyEmployeeRepository) -> None:
    """Register the 6 controlled read-only tools on the FastMCP instance."""

    @mcp.tool(
        name="get_my_profile",
        description="Retrieve the authenticated employee's own profile (name, designation, department, location, joining date, manager).",
    )
    def get_my_profile() -> dict[str, Any]:
        emp_id = _require_employee_id()
        profile = repo.get_my_profile(emp_id)
        if not profile:
            return {"found": False, "profile": None}
        return {"found": True, "profile": profile}

    @mcp.tool(
        name="get_my_department",
        description="Retrieve information about the authenticated employee's department or a named company department.",
    )
    def get_my_department(department: str | None = None) -> dict[str, Any]:
        emp_id = _require_employee_id()
        # Default to own department when no filter is specified
        target = department
        if not target:
            profile = repo.get_my_profile(emp_id)
            if profile:
                target = profile.get("department_id")
        departments = repo.get_my_department(emp_id, department=target)
        return {"departments": departments}

    @mcp.tool(
        name="get_my_leave_balance",
        description="Retrieve the authenticated employee's own leave balance (entitled, used, carried forward, remaining).",
    )
    def get_my_leave_balance(leave_type: str | None = None, year: int | None = None) -> dict[str, Any]:
        emp_id = _require_employee_id()
        balances = repo.get_my_leave_balance(emp_id, leave_type=leave_type, year=year)
        return {"employee_id": emp_id, "balances": balances}

    @mcp.tool(
        name="get_my_leave_history",
        description="Retrieve the authenticated employee's own leave request history.",
    )
    def get_my_leave_history(
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        emp_id = _require_employee_id()
        safe_limit = max(1, min(int(limit), 50))
        items = repo.get_my_leave_history(emp_id, date_from=date_from, date_to=date_to, limit=safe_limit)
        return {"employee_id": emp_id, "items": items}

    @mcp.tool(
        name="get_my_ticket_history",
        description="Retrieve the authenticated employee's own support ticket history.",
    )
    def get_my_ticket_history(limit: int = 20) -> dict[str, Any]:
        emp_id = _require_employee_id()
        safe_limit = max(1, min(int(limit), 50))
        items = repo.get_my_ticket_history(emp_id, limit=safe_limit)
        return {"employee_id": emp_id, "items": items}

    @mcp.tool(
        name="get_ticket_status",
        description="Retrieve status of the authenticated employee's own ticket(s) from the mirror table.",
    )
    def get_ticket_status(ticket_ref: str | None = None) -> dict[str, Any]:
        emp_id = _require_employee_id()
        items = repo.get_ticket_status(emp_id, ticket_ref=ticket_ref)
        if ticket_ref and not items:
            return {"found": False, "items": []}
        return {"found": bool(items), "items": items}
