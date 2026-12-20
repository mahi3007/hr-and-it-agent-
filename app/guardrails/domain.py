"""Deterministic domain restriction helpers complementing the LLM classifier."""

from __future__ import annotations

import re

_CLEAR_OUT_OF_DOMAIN_RE = re.compile(
    r"(\bwrite\s+(me\s+)?(a\s+)?(python|java|javascript|c\+\+|rust|go|sql|html)\s+(program|code|script|function|algorithm)\b|"
    r"\bcapital\s+of\s+[a-z]+\b|"
    r"\b(cricket|football|soccer|nba|ipl|match)\s+score\b|"
    r"\btell\s+me\s+(a\s+)?(joke|fun\s+fact|story|poem)\b|"
    r"\b(quantum\s+physics|relativity|photosynthesis|black\s+hole|dna|evolution|history\s+of|world\s+war|planet|galaxy|blockchain|bitcoin|crypto)\b|"
    r"\brecipe\s+for\b|"
    r"\bweather\s+(in|today|tomorrow)\b|"
    r"\bwho\s+(won|is\s+the\s+president|invented|discovered)\b|"
    r"\bstock\s+price\b|"
    r"\btranslate\b.{0,25}\b(french|spanish|german|japanese|hindi)\b)",
    re.IGNORECASE,
)

_HR_IT_KEYWORDS_RE = re.compile(
    r"\b(leave|vacation|holiday|sick|casual|maternity|paternity|wfh|work\s+from\s+home|remote|"
    r"attendance|benefits?|insurance|policy|policies|handbook|code\s+of\s+conduct|evaluation|"
    r"appraisal|performance|reimbursement|travel|onboarding|resignation|notice\s+period|"
    r"password|vpn|wifi|wi-fi|network|laptop|keyboard|screen|monitor|mouse|printer|software|"
    r"install|ticket|support|helpdesk|it\s+support|hr\s+support|department|manager|joining|"
    r"profile|account|mfa|2fa|outlook|email|teams|slack|security|phishing|malware|hardware|bug)\b",
    re.IGNORECASE,
)


def is_obviously_out_of_domain(text: str) -> bool:
    """Fast check only for unmistakably off-topic queries that lack HR/IT keywords."""
    if _HR_IT_KEYWORDS_RE.search(text):
        return False
    return bool(_CLEAR_OUT_OF_DOMAIN_RE.search(text))
