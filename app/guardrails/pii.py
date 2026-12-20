"""PII detection and redaction using Microsoft Presidio + scoped custom regex backstop.

Honest design note: PII redaction is the LAST line of defense, never the primary
access-control mechanism. Data minimization at the MCP/DB view layer is primary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Official company contacts allowed through output guard
COMPANY_EMAIL_ALLOWLIST = {
    "hr-helpdesk@acme-corp.test",
    "it-helpdesk@acme-corp.test",
    "security@acme-corp.test",
    "support@acme-corp.test",
}

# Scoped entity types (we intentionally do NOT redact PERSON globally so employee/manager names work)
PRESIDIO_SCOPED_ENTITIES = [
    "CREDIT_CARD",
    "PHONE_NUMBER",
    "US_SSN",
    "EMAIL_ADDRESS",
    "IBAN_CODE",
    "IP_ADDRESS",
    "IN_PAN",
    "IN_AADHAAR",
]

# Fast regex backstop (runs even if spaCy model is unavailable or Presidio misses formatting)
_REGEX_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,19}\b")),
    ("US_SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IN_PAN", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")),
    ("IN_AADHAAR", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
    ("PHONE_NUMBER", re.compile(r"(?<!\w)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\w)|\b\+?\d{1,3}[\s.-]\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")),
    ("EMAIL_ADDRESS", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
]


@dataclass
class RedactionResult:
    text: str
    redacted_entities: list[str] = field(default_factory=list)
    had_redaction: bool = False


class PIIRedactor:
    def __init__(self, *, allow_emails: set[str] | None = None, enable_presidio: bool = True) -> None:
        self._allow_emails = {e.lower() for e in (allow_emails or COMPANY_EMAIL_ALLOWLIST)}
        self._analyzer: Any = None
        self._anonymizer: Any = None
        if enable_presidio:
            self._try_init_presidio()

    def _try_init_presidio(self) -> None:
        try:
            from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
            from presidio_analyzer.nlp_engine import NlpEngineProvider
            from presidio_anonymizer import AnonymizerEngine

            # Explicitly use pre-installed en_core_web_sm so startup never downloads 400MB en_core_web_lg
            nlp_config = {
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
            }
            nlp_engine = NlpEngineProvider(nlp_configuration=nlp_config).create_engine()
            analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])
            # Register India PAN & Aadhaar recognizers explicitly
            pan_rec = PatternRecognizer(
                supported_entity="IN_PAN",
                patterns=[Pattern("pan", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", 0.85)],
            )
            aadhaar_rec = PatternRecognizer(
                supported_entity="IN_AADHAAR",
                patterns=[Pattern("aadhaar", r"\b\d{4}\s\d{4}\s\d{4}\b", 0.75)],
            )
            analyzer.registry.add_recognizer(pan_rec)
            analyzer.registry.add_recognizer(aadhaar_rec)
            self._analyzer = analyzer
            self._anonymizer = AnonymizerEngine()
        except Exception:
            # Regex backstop remains active if spaCy model is not installed in a slim test env
            self._analyzer = None
            self._anonymizer = None

    def redact(self, text: str, *, extra_allow_emails: set[str] | None = None) -> RedactionResult:
        if not text:
            return RedactionResult(text=text)

        allowed = self._allow_emails | {e.lower() for e in (extra_allow_emails or set())}
        found_entities: list[str] = []
        current = text

        # 1. Presidio NER + custom recognizers (when loaded)
        if self._analyzer is not None and self._anonymizer is not None:
            try:
                results = self._analyzer.analyze(
                    text=current,
                    entities=PRESIDIO_SCOPED_ENTITIES,
                    language="en",
                )
                filtered = []
                for r in results:
                    snippet = current[r.start : r.end]
                    if r.entity_type == "EMAIL_ADDRESS" and snippet.lower() in allowed:
                        continue
                    filtered.append(r)
                if filtered:
                    found_entities.extend(sorted({r.entity_type for r in filtered}))
                    # Replace from right to left to preserve offsets
                    for r in sorted(filtered, key=lambda x: x.start, reverse=True):
                        current = f"{current[:r.start]}[REDACTED_{r.entity_type}]{current[r.end:]}"
            except Exception:
                pass

        # 2. Deterministic regex backstop (catches split/formatted PII reliably)
        for entity_type, pattern in _REGEX_PATTERNS:
            def _replace(match: re.Match[str], etype: str = entity_type) -> str:
                val = match.group(0)
                if etype == "EMAIL_ADDRESS" and val.lower() in allowed:
                    return val
                if val.startswith("[REDACTED_"):
                    return val
                found_entities.append(etype)
                return f"[REDACTED_{etype}]"

            current = pattern.sub(_replace, current)

        unique = sorted(set(found_entities))
        return RedactionResult(text=current, redacted_entities=unique, had_redaction=bool(unique))
