"""Voice routes: POST /voice/transcribe and POST /voice/speak {message_id} ONLY."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel

from app.api.deps import AuthenticatedUser, enforce_rate_limit, get_container
from app.observability.logging import get_logger
from app.voice.stt import AudioValidationError

router = APIRouter(prefix="/voice", tags=["voice"])
logger = get_logger("routes_voice")


class SpeakRequest(BaseModel):
    message_id: str
    voice: str | None = None


@router.post("/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    user: AuthenticatedUser = Depends(enforce_rate_limit),
    container=Depends(get_container),
):
    data = await audio.read()
    try:
        result = await container.stt.transcribe_upload(
            data,
            filename=audio.filename or "recording.wav",
            content_type=audio.content_type or "audio/wav",
        )
    except AudioValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("stt_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Speech-to-text service failed to process audio.",
        ) from exc

    container.repo.write_audit(
        "voice_transcribed",
        employee_id=user.employee_id,
        detail={"duration_s": result.duration_s, "language": result.language},
    )
    return {
        "transcript": result.transcript,
        "language": result.language,
        "duration_s": result.duration_s,
    }


@router.post("/speak")
async def speak_message(
    body: SpeakRequest,
    user: AuthenticatedUser = Depends(enforce_rate_limit),
    container=Depends(get_container),
):
    # SECURITY: Takes message_id ONLY (never arbitrary text) so TTS cannot bypass output guard!
    msg = container.repo.get_message_for_employee(body.message_id, user.employee_id)
    if not msg:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")
    if msg.get("role") != "assistant" or not msg.get("validated"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only validated assistant messages may be synthesized to speech.",
        )

    try:
        audio_bytes = await container.tts.speak_validated(str(msg["content"]), voice=body.voice)
    except Exception as exc:
        logger.error("tts_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Text-to-speech service failed to synthesize audio.",
        ) from exc

    media_type = "audio/mpeg" if audio_bytes.startswith((b"ID3", b"\xff\xfb", b"\xff\xf3")) else "audio/wav"
    return Response(content=audio_bytes, media_type=media_type)
