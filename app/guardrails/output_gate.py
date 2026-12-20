"""Sentence-gated Output Guard for SSE streaming (architecture §10 & §13).

Instead of raw token passthrough, this gate:
1. Buffers raw LLM tokens internally.
2. Releases validated sentences only at sentence/newline boundaries while holding
   back a lookahead tail so PII split across token chunks is seen whole.
3. Strips disallowed HTML/active content, leaked system-prompt markers, and
   ungrounded `[S#]` citation markers.
4. Supports full-answer final validation and emits a retraction decision if a
   late violation appears across already-emitted text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.guardrails.pii import PIIRedactor

_ACTIVE_HTML_RE = re.compile(r"<\s*(script|iframe|object|embed|style)[^>]*>.*?<\s*/\s*\1\s*>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<\s*/?\s*(script|iframe|object|embed|img|svg|link|meta)[^>]*>", re.IGNORECASE)
_JS_LINK_RE = re.compile(r"javascript\s*:", re.IGNORECASE)
_SYSTEM_LEAK_RE = re.compile(
    r"(<<INTERNAL_SYSTEM_MARKER>>|SYSTEM_INSTRUCTIONS_BEGIN|DO_NOT_REVEAL_PROMPT|CLASSIFY_SYS_PROMPT)",
    re.IGNORECASE,
)
_CITATION_MARKER_RE = re.compile(r"\[S(\d+)\]")
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?;:])\s+|\n+")

SAFE_RETRACTION_MESSAGE = (
    "I've replaced this response because part of it did not pass safety or policy verification. "
    "Please rephrase your HR or IT request or contact the helpdesk directly."
)


@dataclass
class GateFinalResult:
    remaining_text: str
    full_approved_text: str
    retracted: bool = False
    retraction_reason: str | None = None
    redacted_entities: list[str] = field(default_factory=list)
    citation_ids: list[str] = field(default_factory=list)


class SentenceOutputGate:
    """Buffers streaming tokens and releases only sentence-gated, validated text."""

    def __init__(
        self,
        redactor: PIIRedactor,
        *,
        valid_citation_ids: set[str] | None = None,
        tail_hold_chars: int = 48,
        allow_emails: set[str] | None = None,
        require_citations: bool = False,
        caller_employee_id: str | None = None,
    ) -> None:
        self._redactor = redactor
        self._valid_citations = valid_citation_ids
        self._tail_hold_chars = tail_hold_chars
        self._allow_emails = allow_emails or set()
        self._require_citations = require_citations
        self._caller_employee_id = caller_employee_id.upper() if caller_employee_id else None

        self._buffer = ""
        self._raw_full = ""
        self._emitted_full = ""
        self._redacted_entities: set[str] = set()
        self._seen_citations: set[str] = set()
        self._gate_hold_triggered = False

    def _sanitize_chunk(self, text: str) -> str:
        cleaned = _ACTIVE_HTML_RE.sub("", text)
        cleaned = _TAG_RE.sub("", cleaned)
        cleaned = _JS_LINK_RE.sub("", cleaned)

        # Validate/strip citation markers when a citation allowlist is supplied
        if self._valid_citations is not None:
            def _check_cite(m: re.Match[str]) -> str:
                cid = f"S{m.group(1)}"
                if cid in self._valid_citations:
                    self._seen_citations.add(cid)
                    return m.group(0)
                return ""

            cleaned = _CITATION_MARKER_RE.sub(_check_cite, cleaned)

        res = self._redactor.redact(cleaned, extra_allow_emails=self._allow_emails)
        if res.had_redaction:
            self._redacted_entities.update(res.redacted_entities)
        return res.text

    def _has_foreign_employee_leak(self, text: str) -> bool:
        if not self._caller_employee_id:
            return False
        for eid in re.findall(r"\bE\d{3,6}\b", text.upper()):
            if eid != self._caller_employee_id:
                return True
        return False

    def feed(self, token: str) -> str:
        """Accept a raw token from the LLM stream; return approved text to emit (may be '')."""
        if not token:
            return ""
        self._raw_full += token
        self._buffer += token

        # Only release complete sentence(s) while retaining tail_hold_chars
        if len(self._buffer) <= self._tail_hold_chars:
            return ""

        safe_cutoff = len(self._buffer) - self._tail_hold_chars
        matches = list(_SENTENCE_BOUNDARY_RE.finditer(self._buffer[:safe_cutoff]))
        if not matches:
            return ""

        split_idx = matches[-1].end()
        candidate = self._buffer[:split_idx]
        self._buffer = self._buffer[split_idx:]

        if _SYSTEM_LEAK_RE.search(candidate):
            # Hold back for retraction in finalize()
            self._gate_hold_triggered = True
            return ""

        approved = self._sanitize_chunk(candidate)
        self._emitted_full += approved
        return approved

    def finalize(self) -> GateFinalResult:
        """Flush remaining tail and run full-answer verification."""
        if _SYSTEM_LEAK_RE.search(self._raw_full) or self._gate_hold_triggered:
            return GateFinalResult(
                remaining_text="",
                full_approved_text=SAFE_RETRACTION_MESSAGE,
                retracted=True,
                retraction_reason="system_prompt_leak_detected",
                redacted_entities=sorted(self._redacted_entities),
                citation_ids=sorted(self._seen_citations),
            )

        if self._has_foreign_employee_leak(self._raw_full):
            return GateFinalResult(
                remaining_text="",
                full_approved_text=SAFE_RETRACTION_MESSAGE,
                retracted=True,
                retraction_reason="cross_employee_id_leak_detected",
                redacted_entities=sorted(self._redacted_entities),
                citation_ids=sorted(self._seen_citations),
            )

        # Flush remaining buffered tail through sanitizer
        remaining = self._sanitize_chunk(self._buffer) if self._buffer else ""
        self._buffer = ""
        full_approved = self._emitted_full + remaining

        # Full-pass PII check for any entity spanning a prior release boundary
        full_redaction = self._redactor.redact(full_approved, extra_allow_emails=self._allow_emails)
        if full_redaction.had_redaction:
            self._redacted_entities.update(full_redaction.redacted_entities)
            return GateFinalResult(
                remaining_text="",
                full_approved_text=full_redaction.text,
                retracted=True,
                retraction_reason="late_pii_boundary_match",
                redacted_entities=sorted(self._redacted_entities),
                citation_ids=sorted(self._seen_citations),
            )

        # Record any citations in the full text
        if self._valid_citations is not None:
            for m in _CITATION_MARKER_RE.finditer(full_approved):
                cid = f"S{m.group(1)}"
                if cid in self._valid_citations:
                    self._seen_citations.add(cid)

        self._emitted_full = full_approved
        return GateFinalResult(
            remaining_text=remaining,
            full_approved_text=full_approved,
            retracted=False,
            retraction_reason=None,
            redacted_entities=sorted(self._redacted_entities),
            citation_ids=sorted(self._seen_citations),
        )
