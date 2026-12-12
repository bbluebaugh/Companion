"""Speech-to-text service.

``POST /transcribe`` accepts raw WAV bytes in the request body and returns
``{"text": "..."}`` — ``text`` is ``null`` for silence/unintelligible audio.

Engines (``STT_ENGINE``):

- ``google``: Google Web Speech via the ``speech_recognition`` package
  (default, same behavior as the v0.1 monolith, no API key required).
- ``whisper``: fully local transcription via ``faster-whisper``
  (optional dependency: ``pip install faster-whisper``).

Run from the repository root:

    python -m services.stt.service
"""
from __future__ import annotations

import logging
import threading

import numpy as np
import speech_recognition as sr
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from companion.audio_utils import wav_bytes_to_pcm
from companion.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.stt")

settings = get_settings()

recognizer = sr.Recognizer()
_whisper_model = None
_whisper_lock = threading.Lock()

app = FastAPI(title="Companion STT Service", version="0.2")


def _decode_wav(wav_bytes: bytes) -> tuple[bytes, int, int]:
    try:
        frames, sample_rate, sample_width = wav_bytes_to_pcm(wav_bytes)
    except Exception as exc:  # noqa: BLE001 — surface malformed audio as 400
        raise HTTPException(status_code=400, detail=f"Invalid WAV payload: {exc}") from exc
    if sample_width != 2:
        raise HTTPException(
            status_code=400, detail=f"Expected 16-bit audio, found {sample_width * 8}-bit"
        )
    return frames, sample_rate, sample_width


def _transcribe_google(frames: bytes, sample_rate: int, sample_width: int) -> str:
    audio = sr.AudioData(frames, sample_rate, sample_width)
    return recognizer.recognize_google(audio, language=settings.stt_language)


def _transcribe_whisper(frames: bytes, sample_rate: int, _sample_width: int) -> str:
    global _whisper_model
    if sample_rate != 16000:
        raise HTTPException(
            status_code=400, detail=f"Whisper engine expects 16 kHz audio, got {sample_rate} Hz"
        )
    if _whisper_model is None:
        from faster_whisper import WhisperModel  # lazy import: optional dependency

        log.info("Loading faster-whisper model %s ...", settings.whisper_model_size)
        _whisper_model = WhisperModel(settings.whisper_model_size)
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    language = settings.stt_language.split("-")[0]
    with _whisper_lock:
        segments, _info = _whisper_model.transcribe(audio, language=language)
        return " ".join(segment.text.strip() for segment in segments).strip()


def _transcribe_sync(wav_bytes: bytes) -> str:
    frames, sample_rate, sample_width = _decode_wav(wav_bytes)
    engine = settings.stt_engine.strip().lower()
    if engine == "google":
        return _transcribe_google(frames, sample_rate, sample_width)
    if engine == "whisper":
        return _transcribe_whisper(frames, sample_rate, sample_width)
    raise HTTPException(status_code=400, detail=f"Unknown STT engine '{settings.stt_engine}'")


@app.post("/transcribe")
async def transcribe(request: Request):
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Empty request body; expected WAV bytes.")
    try:
        text = await run_in_threadpool(_transcribe_sync, body)
    except sr.UnknownValueError:
        return {"text": None, "detail": "Speech was unintelligible"}
    except sr.RequestError as exc:
        raise HTTPException(status_code=503, detail=f"Speech backend unavailable: {exc}") from exc
    log.info("Transcribed: %r", text)
    return {"text": text.strip() if text and text.strip() else None}


@app.get("/health")
def health():
    return {"status": "ok", "engine": settings.stt_engine, "language": settings.stt_language}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.stt_host, port=settings.stt_port)
