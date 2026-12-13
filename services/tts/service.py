"""Text-to-speech service.

Two engines, selected by ``TTS_ENGINE``:

* ``coqui`` (default) - Coqui XTTS-v2 loaded in-process; the first run
  downloads the model weights. The voice is cloned from the reference clip
  configured as ``VOICE_SAMPLE_PATH``.
* ``audiocpp`` - delegate to a running `audio.cpp
  <https://github.com/0xShug0/audio.cpp>`_ server (OpenAI-compatible
  ``/v1/audio/speech``, see ``scripts/audiocpp_server.example.json`` and the
  README "audio.cpp backend" section). No model is loaded here.

``POST /synthesize`` accepts ``{"text": "..."}`` and returns the synthesized
speech as ``audio/wav`` bytes. Emotion tags (issue #1) are stripped before
synthesis with either engine.

Run from the repository root:

    python -m services.tts.service
"""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from companion.audio_utils import float_samples_to_wav_bytes
from companion.audiocpp import build_speech_request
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


def _base_url() -> str:
    return settings.audio_cpp_base_url.rstrip("/")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _tts
    if settings.tts_engine == "audiocpp":
        log.info(
            "TTS engine=audiocpp: delegating to audio.cpp server at %s (model id %r).",
            _base_url(),
            settings.audio_cpp_model_id,
        )
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(_base_url().removesuffix("/v1") + "/health")
            log.info("audio.cpp /health: %s", resp.status_code)
        except httpx.HTTPError as exc:
            log.warning(
                "audio.cpp server not reachable at %s (%s) - start it with "
                "scripts/audiocpp_server.example.json (see README).",
                _base_url().removesuffix("/v1"),
                exc,
            )
        yield
        return
    from TTS.api import TTS  # heavy import: keep out of module top

    voice_sample = settings.resolve_path(settings.voice_sample_path)
    if not voice_sample.exists():
        log.warning(
            "Voice sample not found at %s — add a 3-10s reference WAV (see docs/ASSET_SETUP.md)",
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


def _synthesize_coqui(text: str, language: str) -> bytes:
    if _tts is None:
        raise HTTPException(status_code=503, detail="TTS model is not loaded yet")
    speaker_wav = str(settings.resolve_path(settings.voice_sample_path))
    with _synth_lock:
        wav = _tts.tts(text=text, speaker_wav=speaker_wav, language=language)
    return float_samples_to_wav_bytes(wav, _tts.synthesizer.output_sample_rate)


async def _synthesize_audiocpp(text: str, language: str, emotion: str | None) -> bytes:
    voice_ref = str(settings.resolve_path(settings.voice_sample_path))
    payload = build_speech_request(
        text,
        model_id=settings.audio_cpp_model_id,
        language=language,
        voice=settings.audio_cpp_voice or None,
        voice_ref=None if settings.audio_cpp_voice else voice_ref,
        emotion=emotion,
        instruct_emotions=settings.audio_cpp_instruct_emotions,
        temperature=settings.audio_cpp_temperature,
        seed=settings.audio_cpp_seed,
        max_mel_tokens=settings.audio_cpp_max_mel_tokens,
    )
    url = f"{_base_url()}/audio/speech"
    try:
        async with httpx.AsyncClient(timeout=settings.service_timeout_seconds) as client:
            resp = await client.post(url, json=payload)
    except httpx.HTTPError as exc:
        log.error("audio.cpp request failed: %s", exc)
        raise HTTPException(
            status_code=502,
            detail=f"audio.cpp server unreachable at {url}: {exc}",
        ) from exc
    if resp.status_code != 200:
        detail = resp.text[:300]
        log.error("audio.cpp returned %s: %s", resp.status_code, detail)
        raise HTTPException(status_code=502, detail=f"audio.cpp speech failed: {detail}")
    return resp.content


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
    if settings.tts_engine == "audiocpp":
        wav_bytes = await _synthesize_audiocpp(text, language, emotion)
        return Response(content=wav_bytes, media_type="audio/wav")
    try:
        wav_bytes = await run_in_threadpool(_synthesize_coqui, text, language)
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
    if settings.tts_engine == "audiocpp":
        return {
            "status": "ok",
            "engine": "audiocpp",
            "audio_cpp_base_url": _base_url(),
            "audio_cpp_model_id": settings.audio_cpp_model_id,
            "voice_sample": str(voice_sample),
            "voice_sample_found": voice_sample.exists(),
            "language": settings.tts_language,
        }
    return {
        "status": "ok" if _tts is not None else "loading",
        "engine": "coqui",
        "model": settings.tts_model_name,
        "voice_sample": str(voice_sample),
        "voice_sample_found": voice_sample.exists(),
        "language": settings.tts_language,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.tts_host, port=settings.tts_port)
