"""Orchestrator service — the pipeline glue and speaker owner.

``POST /v1/utterance`` accepts raw WAV bytes (recorded by the wake-word
service) and runs the full pipeline:

    STT /transcribe  ->  LLM /chat  ->  TTS /synthesize  ->  speaker playback

It returns ``{"status", "transcript", "reply", "played"}``. ``GET /health``
aggregates the health of every downstream service.

Run from the repository root:

    python -m services.orchestrator.service
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from companion import activity
from companion.audio_utils import play_wav_bytes
from companion.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.orchestrator")

settings = get_settings()

_pipeline_lock = asyncio.Lock()
_client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _client
    _client = httpx.AsyncClient(timeout=settings.service_timeout_seconds)
    activity.start_from_settings(settings)
    yield
    activity.stop()
    await _client.aclose()


app = FastAPI(title="Companion Orchestrator", version="0.2", lifespan=lifespan)


def _require_client() -> httpx.AsyncClient:
    if _client is None:
        raise HTTPException(status_code=503, detail="Orchestrator is starting up")
    return _client


async def _transcript_of(wav_bytes: bytes) -> str | None:
    response = await _require_client().post(
        f"{settings.stt_url}/transcribe",
        content=wav_bytes,
        headers={"Content-Type": "audio/wav"},
    )
    if response.status_code >= 400:
        log.warning("STT service returned %s: %s", response.status_code, response.text)
        return None
    text = (response.json().get("text") or "").strip()
    return text or None


async def _reply_for(text: str) -> str:
    response = await _require_client().post(
        f"{settings.llm_service_url}/chat", json={"message": text}
    )
    response.raise_for_status()
    return response.json()["reply"]


async def _synthesized(text: str) -> bytes:
    response = await _require_client().post(f"{settings.tts_url}/synthesize", json={"text": text})
    response.raise_for_status()
    return response.content


async def _speak(text: str) -> None:
    wav_bytes = await _synthesized(text)
    await run_in_threadpool(play_wav_bytes, wav_bytes)


@app.post("/v1/utterance")
async def utterance(request: Request):
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Empty request body; expected WAV bytes.")

    async with _pipeline_lock:
        transcript = None
        status = "ok"
        activity.set_state("thinking")
        try:
            transcript = await _transcript_of(body)
            if transcript is None:
                reply = settings.no_speech_reply
                status = "no-speech"
            else:
                log.info("Heard: %r", transcript)
                try:
                    reply = await _reply_for(transcript)
                except httpx.HTTPError:
                    log.exception("LLM service failure")
                    reply = settings.llm_error_reply
                    status = "llm-error"
        except httpx.HTTPError:
            log.exception("Pipeline failure")
            reply = settings.llm_error_reply
            status = "pipeline-error"

        played = False
        try:
            log.info("Assistant: %s", reply)
            activity.set_state("speaking")
            await _speak(reply)
            played = True
        except Exception:  # noqa: BLE001 — playback issues must not kill the service
            log.exception("TTS/playback failed; reply not spoken")
            status = "tts-failed" if status == "ok" else f"{status}+tts-failed"
        finally:
            activity.set_state("idle")

        return {
            "status": status,
            "transcript": transcript,
            "reply": reply,
            "played": played,
        }


@app.get("/health")
async def health():
    services = {
        "wake_word": f"{settings.wake_word_url}/health",
        "stt": f"{settings.stt_url}/health",
        "llm": f"{settings.llm_service_url}/health",
        "tts": f"{settings.tts_url}/health",
    }

    async def check(name: str, url: str):
        try:
            response = await _require_client().get(url, timeout=5.0)
            return name, {"ok": response.status_code == 200, "detail": response.json()}
        except Exception as exc:  # noqa: BLE001
            return name, {"ok": False, "detail": str(exc)}

    checks = dict(await asyncio.gather(*(check(n, u) for n, u in services.items())))
    return {"status": "ok", "services": checks}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.orchestrator_host, port=settings.orchestrator_port)
