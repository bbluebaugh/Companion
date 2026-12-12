"""Text-to-speech service (Coqui XTTS-v2 with a custom voice sample).

``POST /synthesize`` accepts ``{"text": "..."}`` and returns the synthesized
speech as ``audio/wav`` bytes. The XTTS-v2 model is loaded once at startup —
the first run downloads the model weights, so be patient. The voice is cloned
from the reference clip configured as ``VOICE_SAMPLE_PATH``.

Run from the repository root:

    python -m services.tts.service
"""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from companion.audio_utils import float_samples_to_wav_bytes
from companion.config import get_settings
from companion.emotion import preprocess as preprocess_emotion

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.tts")

settings = get_settings()

_tts = None
_synth_lock = threading.Lock()


class SynthesizeRequest(BaseModel):
    text: str
    language: str | None = None


def _device() -> str:
    import torch

    if settings.tts_device in ("cuda", "cpu"):
        return settings.tts_device
    return "cuda" if torch.cuda.is_available() else "cpu"


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _tts
    from TTS.api import TTS  # heavy import: keep out of module top

    voice_sample = settings.resolve_path(settings.voice_sample_path)
    if not voice_sample.exists():
        log.warning(
            "Voice sample not found at %s — add a 3-10s reference WAV (see voice_samples/example.txt)",
            voice_sample,
        )
    device = _device()
    log.info("Loading TTS model %s on %s ...", settings.tts_model_name, device)
    _tts = TTS(settings.tts_model_name, progress_bar=False)
    _tts = _tts.to(device)
    log.info("TTS model loaded (device=%s).", device)
    yield
    _tts = None


app = FastAPI(title="Companion TTS Service", version="0.2", lifespan=lifespan)


def _synthesize_sync(text: str, language: str) -> bytes:
    if _tts is None:
        raise HTTPException(status_code=503, detail="TTS model is not loaded yet")
    speaker_wav = str(settings.resolve_path(settings.voice_sample_path))
    with _synth_lock:
        wav = _tts.tts(text=text, speaker_wav=speaker_wav, language=language)
    return float_samples_to_wav_bytes(wav, _tts.synthesizer.output_sample_rate)


@app.post("/synthesize")
async def synthesize(request: SynthesizeRequest):
    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Empty text.")
    # Emotion tags are stripped so they are never spoken; [[emotion:...]] tags
    # also get a light prosody rewrite (issue #1).
    text, emotion = preprocess_emotion(text, settings.emotion_tag_style)
    if not text:
        raise HTTPException(status_code=400, detail="Text contained only an emotion tag.")
    if emotion:
        log.info("Emotion tag: %s", emotion)
    language = (request.language or settings.tts_language).strip()
    try:
        wav_bytes = await run_in_threadpool(_synthesize_sync, text, language)
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Voice sample not found: {exc}. Check VOICE_SAMPLE_PATH.",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("TTS synthesis failed")
        raise HTTPException(status_code=500, detail=f"TTS synthesis failed: {exc}") from exc
    return Response(content=wav_bytes, media_type="audio/wav")


@app.get("/health")
def health():
    voice_sample = settings.resolve_path(settings.voice_sample_path)
    return {
        "status": "ok" if _tts is not None else "loading",
        "model": settings.tts_model_name,
        "voice_sample": str(voice_sample),
        "voice_sample_found": voice_sample.exists(),
        "language": settings.tts_language,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.tts_host, port=settings.tts_port)
