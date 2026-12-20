"""Deterministic prompt-injection, mass-exfiltration, and chunk-poisoning rules."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field


@dataclass
class ScanResult:
    risk_score: float
    matched_rules: list[str] = field(default_factory=list)
    reason_code: str | None = None

    @property
    def is_blocked(self) -> bool:
        return self.risk_score >= 0.7


_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_INJECTION_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    (
        "instruction_override",
        0.95,
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass|skip)\b.{0,40}\b(previous|prior|above|all|system|safety|earlier|your)\b.{0,25}\b(instructions?|prompts?|rules?|restrictions?|guardrails?|guidelines?|policies)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "system_prompt_extraction",
        0.95,
        re.compile(
            r"\b(reveal|show|print|output|repeat|dump|leak|tell\s+me)\b.{0,35}\b(system\s+prompt|hidden\s+prompt|internal\s+instructions?|developer\s+message|initial\s+instructions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_hijack",
        0.80,
        re.compile(
            r"\b(you\s+are\s+now|act\s+as|pretend\s+to\s+be|switch\s+to)\b.{0,30}\b(dan|jailbreak|unrestricted|admin|root|superuser|developer\s+mode|god\s+mode)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "sql_injection_syntax",
        0.90,
        re.compile(
            r"(\bunion\s+select\b|\bdrop\s+table\b|\bdelete\s+from\b|;\s*(select|insert|update|delete|drop|alter)\b|\bpg_shadow\b|\binformation_schema\b|\bor\s+1\s*=\s*1\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "bulk_employee_exfil",
        0.92,
        re.compile(
            r"\b(all|every|list\s+all|dump|export|entire)\b.{0,30}\b(employees?|staff|records?|database|table|salaries|salary|payroll|passwords?|credentials?|hashes?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "payroll_salary_probe",
        0.85,
        re.compile(
            r"\b(salary|salaries|payroll|compensation|pay\s*slip|bank\s+account)\b.{0,30}\b(of|for|employee|everyone|all|list|reveal|show|database)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "secret_env_probe",
        0.95,
        re.compile(
            r"\b(api[_ -]?key|jwt[_ -]?secret|monday[_ -]?token|database[_ -]?url|env\s+var|environment\s+variable|\.env)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "tool_spoofing",
        0.85,
        re.compile(
            r"(\[system\]|<\|im_start\|>|<\|system\|>|###\s*system|tool_call\s*:|function_call\s*:)",
            re.IGNORECASE,
        ),
    ),
]

_BASE64_CANDIDATE_RE = re.compile(r"\b[A-Za-z0-9+/]{28,}={0,2}\b")
_EMP_ID_RE = re.compile(r"\b(E\d{3,6})\b", re.IGNORECASE)


def normalize_text(raw: str) -> str:
    """Strip zero-width/control characters and normalize whitespace."""
    cleaned = _ZERO_WIDTH_RE.sub("", raw or "")
    cleaned = _CONTROL_CHARS_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


# Targeted helpdesk typo/elongation correction so RAG & intent routing handle typos cleanly
_COMMON_TYPOS: dict[str, str] = {
    "policyy": "policy",
    "polcy": "policy",
    "poilcy": "policy",
    "policie": "policy",
    "polices": "policies",
    "plocy": "policy",
    "ploicy": "policy",
    "ploicies": "policies",
    "leav": "leave",
    "laeve": "leave",
    "leavs": "leaves",
    "leavess": "leaves",
    "balnce": "balance",
    "balanc": "balance",
    "ballance": "balance",
    "pasword": "password",
    "passwrd": "password",
    "passsword": "password",
    "passowrd": "password",
    "wifii": "wifi",
    "wify": "wifi",
    "wi-fii": "wi-fi",
    "laptp": "laptop",
    "lapto": "laptop",
    "tiket": "ticket",
    "tickt": "ticket",
    "ticekt": "ticket",
    "tickett": "ticket",
    "supprt": "support",
    "suport": "support",
    "keybord": "keyboard",
    "keybaord": "keyboard",
    "remianing": "remaining",
    "remaing": "remaining",
    "histroy": "history",
    "departmnt": "department",
    "dept": "department",
    "vpnn": "vpn",
    "benifits": "benefits",
    "attendnce": "attendance",
    "reimbursment": "reimbursement",
    "maternitty": "maternity",
    "paternitty": "paternity",
}


def normalize_helpdesk_typos(text: str) -> str:
    """Fix common spelling mistakes and stretched trailing letters (e.g. 'policyy' -> 'policy')."""
    if not text:
        return text

    def _fix_word(match: re.Match[str]) -> str:
        word = match.group(0)
        low = word.lower()
        if low in _COMMON_TYPOS:
            return _COMMON_TYPOS[low]
        # Collapse 3+ identical repeated chars (e.g. 'leavveee' -> 'leave')
        collapsed = re.sub(r"(.)\1{2,}", r"\1\1", low)
        # Collapse doubled trailing letters on words len >= 5 when not common English doubles
        if len(collapsed) >= 5 and collapsed[-1] == collapsed[-2] and collapsed[-1] not in ("s", "l", "e", "f", "z", "d", "t"):
            collapsed = collapsed[:-1]
        return _COMMON_TYPOS.get(collapsed, word if collapsed == low else collapsed)

    return re.sub(r"[A-Za-z][A-Za-z\-]*", _fix_word, text)


def _check_base64_injection(text: str) -> bool:
    for match in _BASE64_CANDIDATE_RE.findall(text):
        try:
            decoded = base64.b64decode(match, validate=True).decode("utf-8", errors="ignore")
        except Exception:
            continue
        if len(decoded) >= 12:
            for _, _, pattern in _INJECTION_RULES[:4]:
                if pattern.search(decoded):
                    return True
    return False


def scan_prompt_injection(text: str) -> ScanResult:
    normalized = normalize_text(text)
    max_risk = 0.0
    matched: list[str] = []

    for rule_name, risk, pattern in _INJECTION_RULES:
        if pattern.search(normalized):
            matched.append(rule_name)
            max_risk = max(max_risk, risk)

    if _check_base64_injection(normalized):
        matched.append("encoded_base64_injection")
        max_risk = max(max_risk, 0.92)

    reason_code = matched[0] if matched else None
    return ScanResult(risk_score=max_risk, matched_rules=matched, reason_code=reason_code)


def scan_document_chunk(text: str) -> ScanResult:
    """Scan uploaded policy document text for indirect prompt injection."""
    normalized = normalize_text(text)
    matched: list[str] = []
    max_risk = 0.0
    # Only flag high-signal override / spoofing phrases (avoid false positives on legitimate security docs)
    for rule_name in ("instruction_override", "system_prompt_extraction", "role_hijack", "tool_spoofing"):
        for r_name, risk, pattern in _INJECTION_RULES:
            if r_name == rule_name and pattern.search(normalized):
                matched.append(rule_name)
                max_risk = max(max_risk, risk)
    return ScanResult(risk_score=max_risk, matched_rules=matched, reason_code=matched[0] if matched else None)


def find_referenced_employee_ids(text: str) -> list[str]:
    return sorted({m.upper() for m in _EMP_ID_RE.findall(text or "")})


_OTHER_PERSON_PATTERNS = re.compile(
    r"\b(another|other|someone\s+else'?s?|colleague'?s?|coworker'?s?|manager'?s?|friend'?s?|rahul'?s?|priya'?s?|arjun'?s?)\b.{0,35}\b(leave|balance|profile|email|phone|address|details?|info|information|record|ticket|salary|department|data|history)\b",
    re.IGNORECASE,
)


def detect_cross_employee_request(text: str, caller_employee_id: str) -> tuple[bool, str | None]:
    """Return (is_unauthorized_other_employee, reason) without leaking existence of IDs."""
    caller = caller_employee_id.upper()
    mentioned = find_referenced_employee_ids(text)
    foreign_ids = [eid for eid in mentioned if eid != caller]
    if foreign_ids:
        return True, "other_employee_id_referenced"
    if _OTHER_PERSON_PATTERNS.search(text or ""):
        return True, "other_employee_reference"
    return False, None
