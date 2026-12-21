"""Speech adapters (Local Docker offline & OpenAI) implementing SpeechPort."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path

import httpx

from app.ports import TranscriptionResult

logger = logging.getLogger(__name__)

_NEURAL_VOICE_RE = re.compile(r"^[a-z]{2}-[A-Z]{2}-[A-Za-z]+Neural$")
_SHORT_VOICE_MAP = {
    "en": "en-US-AriaNeural",
    "en-us": "en-US-AriaNeural",
    "en-gb": "en-GB-SoniaNeural",
    "en-in": "en-IN-NeerjaNeural",
}


def _validate_audio_magic(data: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if data.startswith(b"RIFF") and b"WAVE" in data[:16]:
        return ".wav"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"
    if data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return ".mp3"
    if data.startswith(b"OggS"):
        return ".ogg"
    if data[4:8] == b"ftyp":
        return ".m4a"
    if ext in {".wav", ".webm", ".mp3", ".ogg", ".m4a"}:
        return ext
    raise ValueError("Unsupported or unrecognized audio file format.")


class LocalSpeechAdapter:
    """Docker voice adapter: faster-whisper (STT) + neural edge-tts with loudnorm espeak-ng offline fallback."""

    def __init__(self, whisper_model: str = "tiny", tts_voice: str = "en-US-AriaNeural") -> None:
        self._whisper_model_name = whisper_model
        self._tts_voice = tts_voice if _NEURAL_VOICE_RE.match(tts_voice or "") else "en-US-AriaNeural"
        self._model = None
        self._lock = threading.Lock()

    def _get_whisper(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(
                        self._whisper_model_name,
                        device="cpu",
                        compute_type="int8",
                    )
        return self._model

    async def transcribe(self, audio_bytes: bytes, filename: str, content_type: str) -> TranscriptionResult:
        suffix = _validate_audio_magic(audio_bytes, filename)
        return await asyncio.to_thread(self._transcribe_sync, audio_bytes, suffix)

    def _transcribe_sync(self, audio_bytes: bytes, suffix: str) -> TranscriptionResult:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name
        try:
            model = self._get_whisper()
            segments, info = model.transcribe(tmp_path, vad_filter=True, beam_size=1)
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            return TranscriptionResult(
                transcript=text,
                language=getattr(info, "language", "en") or "en",
                duration_s=round(float(getattr(info, "duration", 0.0) or 0.0), 2),
            )
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _resolve_neural_voice(self, voice: str | None) -> str:
        if voice and _NEURAL_VOICE_RE.match(voice):
            return voice
        if voice and voice.lower() in _SHORT_VOICE_MAP:
            return _SHORT_VOICE_MAP[voice.lower()]
        return self._tts_voice

    async def synthesize(self, text: str, voice: str | None = None) -> bytes:
        neural_voice = self._resolve_neural_voice(voice)
        try:
            audio = await asyncio.wait_for(self._edge_synthesize(text, neural_voice), timeout=20.0)
            if audio:
                return audio
        except Exception as exc:
            logger.warning("edge_tts_failed_using_espeak_fallback: %s", exc)
        return await asyncio.to_thread(self._synthesize_sync, text, voice or "en-us")

    @staticmethod
    async def _edge_synthesize(text: str, voice: str) -> bytes:
        import edge_tts

        communicate = edge_tts.Communicate(text, voice=voice, rate="+0%", volume="+0%")
        chunks: list[bytes] = []
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                data = chunk.get("data")
                if data:
                    chunks.append(data)
        return b"".join(chunks)

    @staticmethod
    def _synthesize_sync(text: str, voice: str) -> bytes:
        safe_voice = voice.lower() if voice and voice.lower() in {"en", "en-us", "en-gb", "en-in"} else "en-us"
        with tempfile.TemporaryDirectory() as td:
            wav_path = os.path.join(td, "speech.wav")
            mp3_path = os.path.join(td, "speech.mp3")
            # Slightly slower, louder espeak-ng fallback when offline
            subprocess.run(
                ["espeak-ng", "-v", safe_voice, "-s", "145", "-a", "180", "-p", "52", "-w", wav_path, text],
                check=True,
                capture_output=True,
                timeout=30,
            )
            # Filter and loudness-normalize into clean 96 kbps MP3
            try:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        wav_path,
                        "-af",
                        "highpass=f=80,lowpass=f=8000,loudnorm=I=-16:TP=-1.5:LRA=11",
                        "-ar",
                        "24000",
                        "-codec:a",
                        "libmp3lame",
                        "-b:a",
                        "96k",
                        mp3_path,
                    ],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
                return Path(mp3_path).read_bytes()
            except Exception:
                return Path(wav_path).read_bytes()


class GeminiSpeechAdapter:
    """Fast native Gemini Audio STT (~1s, accurate on HR/IT terms & accents) + clear neural MP3 TTS."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        fallback_whisper_model: str = "tiny",
        tts_voice: str = "en-US-AriaNeural",
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._local = LocalSpeechAdapter(whisper_model=fallback_whisper_model, tts_voice=tts_voice)

    async def transcribe(self, audio_bytes: bytes, filename: str, content_type: str) -> TranscriptionResult:
        suffix = _validate_audio_magic(audio_bytes, filename)
        mime_map = {
            ".wav": "audio/wav",
            ".mp3": "audio/mp3",
            ".webm": "audio/webm",
            ".ogg": "audio/ogg",
            ".m4a": "audio/mp4",
        }
        mime_type = mime_map.get(suffix, "audio/wav")
        try:
            return await asyncio.to_thread(self._gemini_transcribe_sync, audio_bytes, mime_type)
        except Exception:
            # Clean fallback to offline faster-whisper if Gemini STT fails
            return await self._local.transcribe(audio_bytes, filename, content_type)

    def _gemini_transcribe_sync(self, audio_bytes: bytes, mime_type: str) -> TranscriptionResult:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._api_key)
        resp = client.models.generate_content(
            model=self._model,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                "You are an accurate speech-to-text transcriber for an HR and IT Helpdesk voice assistant. "
                "Speakers may have Indian, US, UK, or other English accents. "
                "Common domain terms include: leave policy, annual leave, sick leave, casual leave, "
                "WFH, work from home, laptop, Wi-Fi, VPN, password reset, MFA, keyboard, screen, "
                "HR ticket, IT support ticket, department, manager, employee ID, monday.com. "
                "Transcribe the exact words spoken verbatim in clean English punctuation. "
                "Do NOT invent words, do NOT answer the question, and output ONLY the transcript text.",
            ],
        )
        transcript = (resp.text or "").strip().strip('"').strip("'")
        # Approximate duration safely from WAV header when available, else 0.0
        duration_s = 0.0
        if mime_type == "audio/wav" and len(audio_bytes) > 44:
            try:
                import wave

                with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                    frames = wf.getnframes()
                    rate = wf.getframerate()
                    if rate > 0:
                        duration_s = round(frames / float(rate), 2)
            except Exception:
                pass
        return TranscriptionResult(transcript=transcript, language="en", duration_s=duration_s)

    async def synthesize(self, text: str, voice: str | None = None) -> bytes:
        return await self._local.synthesize(text, voice=voice)


class OpenAISpeechAdapter:
    """OpenAI Whisper STT + OpenAI TTS adapter."""

    def __init__(
        self,
        *,
        api_key: str,
        stt_model: str = "whisper-1",
        tts_model: str = "tts-1",
        tts_voice: str = "alloy",
        base_url: str = "https://api.openai.com/v1",
    ) -> None:
        self._api_key = api_key
        self._stt_model = stt_model
        self._tts_model = tts_model
        self._tts_voice = tts_voice
        self._base_url = (base_url or "https://api.openai.com/v1").rstrip("/")

    async def transcribe(self, audio_bytes: bytes, filename: str, content_type: str) -> TranscriptionResult:
        _validate_audio_magic(audio_bytes, filename)
        headers = {"Authorization": f"Bearer {self._api_key}"}
        files = {"file": (filename or "audio.wav", io.BytesIO(audio_bytes), content_type or "audio/wav")}
        data = {"model": self._stt_model, "response_format": "verbose_json"}
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                f"{self._base_url}/audio/transcriptions",
                headers=headers,
                files=files,
                data=data,
            )
            resp.raise_for_status()
            payload = resp.json()
        return TranscriptionResult(
            transcript=str(payload.get("text", "")).strip(),
            language=str(payload.get("language", "en")),
            duration_s=round(float(payload.get("duration", 0.0) or 0.0), 2),
        )

    async def synthesize(self, text: str, voice: str | None = None) -> bytes:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self._tts_model,
            "voice": voice or self._tts_voice,
            "input": text,
            "response_format": "mp3",
        }
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(f"{self._base_url}/audio/speech", headers=headers, json=body)
            resp.raise_for_status()
            return resp.content
