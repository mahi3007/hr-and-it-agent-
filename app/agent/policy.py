"""Deterministic agent policies (intent hints, tool fallback, confirmation matcher)."""

from __future__ import annotations

import re
from typing import Literal

IntentType = Literal[
    "policy_qa",
    "personal_data",
    "ticket_create",
    "ticket_status",
    "troubleshoot",
    "chitchat_refuse",
]

_TICKET_CREATE_RE = re.compile(
    r"\b(create|open|raise|log|file|submit)\b.{0,30}\b(ticket|support\s+request|it\s+request|hr\s+request)\b",
    re.IGNORECASE,
)
_TICKET_STATUS_RE = re.compile(
    r"\b(status|track|where\s+is|check|update\s+on)\b.{0,25}\b(my\s+)?(tickets?|support\s+requests?)\b|\bmy\s+ticket\s+history\b|\bprevious\s+tickets?\b",
    re.IGNORECASE,
)
_PERSONAL_LEAVE_BAL_RE = re.compile(
    r"(\b(how\s+many|remaining|left|available|balance|check|show|get|tell\s+me|what\s+is|can\s+i\s+take)\b.{0,40}\b(annual\s+|sick\s+|casual\s+|paid\s+|vacation\s+)?(leaves?|days?\s+off|time\s+off|pto)(\s+(days?|balance|remaining|left|can\s+i\s+take|do\s+i\s+have))?\b|"
    r"\bmy\s+(annual\s+|sick\s+|casual\s+)?(leaves?|days?\s+off|time\s+off|pto)\b)",
    re.IGNORECASE,
)
_GENERAL_POLICY_SUBJECT_RE = re.compile(
    r"\b(policy|policies|entitled|entitlement|employees?|full[- ]time|carry\s+forward|accru\w*|company\s+rule|rules?|notice\s+period|medical\s+certificate)\b",
    re.IGNORECASE,
)
_PERSONAL_LEAVE_HIST_RE = re.compile(
    r"\b(my|show|list|previous|past|recent)\b.{0,25}\b(leaves?\s+(history|requests?|transactions?)|past\s+leaves?|leave\s+taken)\b",
    re.IGNORECASE,
)
_PERSONAL_PROFILE_RE = re.compile(
    r"\b(what\s+is|show|get|tell\s+me)\b.{0,20}\bmy\s+(profile|department|designation|manager|joining\s+date|location|employee\s+(id|details|info))\b",
    re.IGNORECASE,
)
_TROUBLESHOOT_RE = re.compile(
    r"\b(not\s+connecting|not\s+working|won'?t\s+connect|cannot\s+connect|can'?t\s+connect|"
    r"broken|malfunctioning|keeps?\s+disconnecting|error\s+code|hangs?\s+at|locked\s+out|issue\s+with|problem\s+with)\b",
    re.IGNORECASE,
)
_POLICY_RE = re.compile(
    r"\b(policy|policies|procedure|how\s+do\s+i|how\s+to|eligibility|entitled|entitlement|rules?|carry\s+forward|"
    r"wfh|work\s+from\s+home|remote\s+work|maternity|paternity|medical\s+certificate|"
    r"reimbursement|travel|allowance|complexity|configure|reset\s+my\s+password|vpn\s+access)\b",
    re.IGNORECASE,
)


_TICKET_DETAIL_KEYWORDS_RE = re.compile(
    r"\b(laptop|wifi|wi-fi|network|vpn|password|mfa|2fa|locked|lockout|keyboard|screen|monitor|mouse|"
    r"printer|software|install|outlook|email|teams|slack|crash|slow|error|broken|malfunction|"
    r"not\s+working|not\s+connecting|cannot|can'?t|won'?t|issue\s+with|problem\s+with|bug|access|"
    r"leave\s+request|payroll|insurance|benefit|attendance|onboarding|reimbursement|exception|missing)\b",
    re.IGNORECASE,
)


_AFFIRMATIVE_RE = re.compile(
    r"^\s*(yes|yeah|yep|yup|sure|ok|okay|please|go\s+ahead|do\s+it|create\s+it|open\s+it|raise\s+it|"
    r"yes\s+please|yes\s*,?\s*(please\s+)?(create|open|raise|log|file)\s*(a\s+|an\s+|the\s+)?(it\s+|hr\s+)?(ticket|one)?|"
    r"please\s+(create|open|raise)\s*(a\s+|an\s+|the\s+)?(it\s+|hr\s+)?(ticket|one)?)\s*[.!?]*\s*$",
    re.IGNORECASE,
)


def is_affirmative_reply(text: str) -> bool:
    """Return True when the employee says 'yes' / 'create it' after a ticket offer."""
    return bool(_AFFIRMATIVE_RE.match(text or ""))


def needs_ticket_clarification(text: str) -> bool:
    """Return True if the user asked to raise a ticket WITHOUT describing the problem yet."""
    cleaned = re.sub(
        r"\b(please|can\s+you|could\s+you|i\s+want\s+to|i\s+need\s+to|help\s+me|raise|create|open|log|file|submit|"
        r"a|an|the|new|support|ticket|request|to|for|with|in|my|team|department|hr|it|desk|helpdesk)\b",
        " ",
        text or "",
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"[^a-zA-Z0-9]+", " ", cleaned).strip()
    # If after stripping boilerplate there are < 2 meaningful words AND no issue keyword -> ask what the issue is!
    if len(cleaned.split()) < 2 and not _TICKET_DETAIL_KEYWORDS_RE.search(text or ""):
        return True
    return False


def is_confident_personal_tool_query(text: str) -> bool:
    """True when deterministic_tool_fallback can skip an extra 4-5s LLM tool-selection roundtrip."""
    return bool(
        _PERSONAL_LEAVE_BAL_RE.search(text)
        or _PERSONAL_LEAVE_HIST_RE.search(text)
        or _PERSONAL_PROFILE_RE.search(text)
        or _TICKET_STATUS_RE.search(text)
    )


def deterministic_intent_hint(text: str) -> tuple[Literal["hr", "it", "other"], IntentType] | None:
    """High-precision deterministic hints for core helpdesk intents."""
    if _TICKET_CREATE_RE.search(text):
        cat: Literal["hr", "it"] = "hr" if re.search(r"\b(hr|leave|payroll|benefit)\b", text, re.I) else "it"
        return cat, "ticket_create"
    if _TICKET_STATUS_RE.search(text):
        return "it", "ticket_status"
    if _PERSONAL_LEAVE_HIST_RE.search(text):
        return "hr", "personal_data"
    if _PERSONAL_LEAVE_BAL_RE.search(text) and not _GENERAL_POLICY_SUBJECT_RE.search(text):
        return "hr", "personal_data"
    if _PERSONAL_PROFILE_RE.search(text):
        return "hr", "personal_data"
    if _TROUBLESHOOT_RE.search(text) and re.search(r"\b(laptop|wifi|wi-fi|vpn|keyboard|screen|network|printer|mouse|outlook|teams|account)\b", text, re.I):
        return "it", "troubleshoot"
    if _POLICY_RE.search(text):
        cat = "it" if re.search(r"\b(password|vpn|wifi|wi-fi|laptop|mfa|2fa|security|phishing|software|network)\b", text, re.I) else "hr"
        return cat, "policy_qa"
    return None


def deterministic_tool_fallback(text: str, intent: str) -> list[dict]:
    """Safe allowlisted fallback when a small local model skips tool_calls."""
    low = text.lower()
    if intent == "ticket_status":
        if "history" in low or "all my" in low:
            return [{"name": "get_my_ticket_history", "args": {"limit": 10}}]
        return [{"name": "get_ticket_status", "args": {}}]
    if intent == "personal_data":
        if any(k in low for k in ("history", "previous", "past", "transaction")):
            return [{"name": "get_my_leave_history", "args": {"limit": 20}}]
        if any(k in low for k in ("balance", "remaining", "left", "how many", "can i take", "available", "days off", "pto")):
            leave_type = None
            for lt in ("annual", "sick", "casual"):
                if lt in low:
                    leave_type = lt
                    break
            args = {"year": 2026}
            if leave_type:
                args["leave_type"] = leave_type
            return [{"name": "get_my_leave_balance", "args": args}]
        if "department" in low:
            return [{"name": "get_my_department", "args": {}}]
        if "ticket" in low:
            return [{"name": "get_my_ticket_history", "args": {"limit": 10}}]
        return [{"name": "get_my_profile", "args": {}}]
    return []
