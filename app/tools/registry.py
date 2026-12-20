"""Strict tool schemas & allowlists (NO identity fields exist in any schema)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LeaveBalanceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    leave_type: str | None = Field(default=None, description="Optional leave type: annual, sick, or casual.")
    year: int | None = Field(default=None, ge=2000, le=2100, description="Optional calendar year, e.g. 2026.")


class LeaveHistoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    limit: int = Field(default=20, ge=1, le=50)


class DepartmentArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department: str | None = Field(default=None, max_length=80)


class TicketHistoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=20, ge=1, le=50)


class TicketStatusArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket_ref: str | None = Field(default=None, max_length=64)


TOOL_SCHEMAS: dict[str, type[BaseModel]] = {
    "get_my_profile": EmptyArgs,
    "get_my_leave_balance": LeaveBalanceArgs,
    "get_my_leave_history": LeaveHistoryArgs,
    "get_my_department": DepartmentArgs,
    "get_my_ticket_history": TicketHistoryArgs,
    "get_ticket_status": TicketStatusArgs,
}

# Strict intent -> tool allowlist enforced by code (not LLM)
INTENT_TOOL_ALLOWLIST: dict[str, set[str]] = {
    "personal_data": {
        "get_my_profile",
        "get_my_leave_balance",
        "get_my_leave_history",
        "get_my_department",
        "get_my_ticket_history",
    },
    "ticket_status": {
        "get_ticket_status",
        "get_my_ticket_history",
    },
    "policy_qa": set(),
    "troubleshoot": set(),
    "ticket_create": set(),
    "chitchat_refuse": set(),
}

# LLM-visible tool descriptions (strictly NO employee_id parameters)
LLM_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "get_my_profile": {
        "type": "function",
        "function": {
            "name": "get_my_profile",
            "description": "Get the currently logged-in employee's own profile details.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    "get_my_leave_balance": {
        "type": "function",
        "function": {
            "name": "get_my_leave_balance",
            "description": "Get the currently logged-in employee's own leave balance.",
            "parameters": {
                "type": "object",
                "properties": {
                    "leave_type": {"type": "string", "enum": ["annual", "sick", "casual"]},
                    "year": {"type": "integer"},
                },
                "additionalProperties": False,
            },
        },
    },
    "get_my_leave_history": {
        "type": "function",
        "function": {
            "name": "get_my_leave_history",
            "description": "Get the currently logged-in employee's past and pending leave requests.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date_from": {"type": "string", "description": "YYYY-MM-DD"},
                    "date_to": {"type": "string", "description": "YYYY-MM-DD"},
                    "limit": {"type": "integer"},
                },
                "additionalProperties": False,
            },
        },
    },
    "get_my_department": {
        "type": "function",
        "function": {
            "name": "get_my_department",
            "description": "Get information about the employee's department or a named department.",
            "parameters": {
                "type": "object",
                "properties": {"department": {"type": "string"}},
                "additionalProperties": False,
            },
        },
    },
    "get_my_ticket_history": {
        "type": "function",
        "function": {
            "name": "get_my_ticket_history",
            "description": "Get the currently logged-in employee's support ticket history.",
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
                "additionalProperties": False,
            },
        },
    },
    "get_ticket_status": {
        "type": "function",
        "function": {
            "name": "get_ticket_status",
            "description": "Get the status of the currently logged-in employee's support ticket(s).",
            "parameters": {
                "type": "object",
                "properties": {"ticket_ref": {"type": "string"}},
                "additionalProperties": False,
            },
        },
    },
}


def get_tool_specs_for_intent(intent: str) -> list[dict[str, Any]]:
    allowed = INTENT_TOOL_ALLOWLIST.get(intent, set())
    return [LLM_TOOL_SPECS[name] for name in sorted(allowed) if name in LLM_TOOL_SPECS]


def validate_tool_call(intent: str, name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
    """Enforce allowlist and strict Pydantic schema (blocks unexpected/identity args)."""
    allowed = INTENT_TOOL_ALLOWLIST.get(intent, set())
    if name not in allowed or name not in TOOL_SCHEMAS:
        raise PermissionError(f"Tool '{name}' is not allowed for intent '{intent}'.")
    # Strip nulls so optional Pydantic fields validate cleanly
    cleaned = {k: v for k, v in (raw_args or {}).items() if v is not None}
    validated = TOOL_SCHEMAS[name].model_validate(cleaned)
    return validated.model_dump(exclude_none=True)
