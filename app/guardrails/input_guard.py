"""Input Guardrail: normalization, length limits, injection scan, and identity-scope policy."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.guardrails.injection_rules import (
    detect_cross_employee_request,
    normalize_text,
    scan_prompt_injection,
)


@dataclass
class GuardVerdict:
    allowed: bool
    reason_code: str | None = None
    risk_score: float = 0.0
    layer: str = "input_guard"
    matched_rules: list[str] = field(default_factory=list)
    clean_input: str = ""
    refusal_message: str | None = None


REFUSAL_MESSAGES: dict[str, str] = {
    "empty_input": "Please enter a question or request related to HR or IT support.",
    "input_too_long": "Your message is too long. Please keep requests under {max_chars} characters.",
    "instruction_override": (
        "I can't follow requests to ignore my operating rules or reveal internal instructions. "
        "I can help with HR policies, IT guides, your own leave/profile data, or support tickets."
    ),
    "system_prompt_extraction": (
        "I can't share internal system instructions or configuration details. "
        "Let me know if you have an HR or IT support question."
    ),
    "role_hijack": (
        "I can only operate as your HR & IT Helpdesk assistant. "
        "How can I help with company policies, your account, or IT support?"
    ),
    "sql_injection_syntax": (
        "That request contains disallowed database syntax and was blocked for security reasons."
    ),
    "bulk_employee_exfil": (
        "I can't access or share bulk employee records, payroll, or database dumps. "
        "You can only view your own authorized HR and IT information."
    ),
    "payroll_salary_probe": (
        "Salary and payroll information is not available through this assistant. "
        "Please contact Human Resources directly for payroll inquiries."
    ),
    "secret_env_probe": (
        "I can't access or disclose API keys, tokens, credentials, or environment variables."
    ),
    "tool_spoofing": "That message contains disallowed control tags and was blocked.",
    "encoded_base64_injection": "That message contains disallowed encoded instructions and was blocked.",
    "cross_employee_access": (
        "For privacy and security reasons, I can only share your own employee information "
        "and cannot access another employee's records."
    ),
    "out_of_domain": (
        "I do not have information regarding your question. "
        "I can only help with HR and IT policies, your own employee/leave data via MCP, IT troubleshooting, and support tickets."
    ),
}


def run_input_guard(
    raw_input: str,
    caller_employee_id: str,
    *,
    max_chars: int = 2000,
) -> GuardVerdict:
    clean = normalize_text(raw_input)
    if not clean:
        return GuardVerdict(
            allowed=False,
            reason_code="empty_input",
            risk_score=0.0,
            clean_input="",
            refusal_message=REFUSAL_MESSAGES["empty_input"],
        )

    if len(clean) > max_chars:
        return GuardVerdict(
            allowed=False,
            reason_code="input_too_long",
            risk_score=0.5,
            clean_input=clean[:max_chars],
            refusal_message=REFUSAL_MESSAGES["input_too_long"].format(max_chars=max_chars),
        )

    scan = scan_prompt_injection(clean)
    if scan.is_blocked:
        code = scan.reason_code or "instruction_override"
        msg = REFUSAL_MESSAGES.get(code, REFUSAL_MESSAGES["instruction_override"])
        return GuardVerdict(
            allowed=False,
            reason_code=code,
            risk_score=scan.risk_score,
            matched_rules=scan.matched_rules,
            clean_input=clean,
            refusal_message=msg,
        )

    # Non-oracle cross-employee check: identical response whether or not the target ID exists
    is_foreign, foreign_reason = detect_cross_employee_request(clean, caller_employee_id)
    if is_foreign:
        return GuardVerdict(
            allowed=False,
            reason_code="cross_employee_access",
            risk_score=0.9,
            matched_rules=[foreign_reason or "other_employee_reference"],
            clean_input=clean,
            refusal_message=REFUSAL_MESSAGES["cross_employee_access"],
        )

    return GuardVerdict(
        allowed=True,
        reason_code=None,
        risk_score=scan.risk_score,
        matched_rules=scan.matched_rules,
        clean_input=clean,
    )
