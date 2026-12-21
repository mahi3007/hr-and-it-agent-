"""Text-to-Speech service — ONLY voices validated messages owned by the caller."""

from __future__ import annotations

import re

from app.ports import SpeechPort

_CITATION_TAG_RE = re.compile(r"\s*\[S\d+\]")
_LONG_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_MARKDOWN_RE = re.compile(r"[`*_#]+")


def prepare_text_for_speech(text: str) -> str:
    """Strip citation markers, markdown symbols, and long UUIDs before speaking."""
    cleaned = _CITATION_TAG_RE.sub("", text)
    cleaned = _LONG_UUID_RE.sub("your ticket reference", cleaned)
    cleaned = re.sub(r"https?://\S+", "the linked page", cleaned)
    cleaned = _MARKDOWN_RE.sub("", cleaned)
    cleaned = re.sub(r"\n+\s*[-•]\s*", ". ", cleaned)
    cleaned = re.sub(r"\n+", ". ", cleaned)
    cleaned = re.sub(r"\s*([.,!?;:])\s*", r"\1 ", cleaned)
    cleaned = re.sub(r"\.\s*\.", ".", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:1500]


class TTSService:
    def __init__(self, speech: SpeechPort) -> None:
        self._speech = speech

    async def speak_validated(self, text: str, *, voice: str | None = None) -> bytes:
        spoken_text = prepare_text_for_speech(text)
        if not spoken_text:
            raise ValueError("Nothing safe to speak in this message.")
        return await self._speech.synthesize(spoken_text, voice=voice)
