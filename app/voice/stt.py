"""Speech-to-Text service enforcing upload size, MIME, and duration limits."""

from __future__ import annotations

from app.ports import SpeechPort, TranscriptionResult

ALLOWED_AUDIO_TYPES = {
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mpeg",
    "audio/mp3",
    "audio/webm",
    "audio/ogg",
    "audio/mp4",
    "audio/m4a",
    "application/octet-stream",
}


class AudioValidationError(ValueError):
    def __init__(self, message: str, status_code: int = 415) -> None:
        super().__init__(message)
        self.status_code = status_code


class STTService:
    def __init__(self, speech: SpeechPort, *, max_bytes: int = 10 * 1024 * 1024, max_seconds: int = 60) -> None:
        self._speech = speech
        self._max_bytes = max_bytes
        self._max_seconds = max_seconds

    async def transcribe_upload(self, data: bytes, filename: str, content_type: str) -> TranscriptionResult:
        if not data:
            raise AudioValidationError("Audio file is empty.", status_code=422)
        if len(data) > self._max_bytes:
            raise AudioValidationError(
                f"Audio exceeds maximum size ({self._max_bytes // (1024 * 1024)} MB).",
                status_code=413,
            )
        ctype = (content_type or "application/octet-stream").split(";")[0].strip().lower()
        if ctype not in ALLOWED_AUDIO_TYPES:
            raise AudioValidationError(f"Unsupported audio MIME type '{ctype}'.", status_code=415)

        try:
            result = await self._speech.transcribe(data, filename, ctype)
        except ValueError as exc:
            raise AudioValidationError(str(exc), status_code=415) from exc

        if result.duration_s > self._max_seconds:
            raise AudioValidationError(
                f"Audio exceeds maximum duration ({self._max_seconds}s).",
                status_code=413,
            )
        if not result.transcript.strip():
            raise AudioValidationError("Could not recognize clear speech in the audio.", status_code=422)
        return result
