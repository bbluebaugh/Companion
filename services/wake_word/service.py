"""Wake word / audio input service.

Owns the microphone. Streams 16 kHz int16 frames to openWakeWord; when the
configured wake word crosses the threshold it records one spoken phrase,
forwards the recorded WAV bytes to the orchestrator, and resumes listening.

Run from the repository root:

    python -m services.wake_word.service
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

import httpx
import numpy as np
import pyaudio
import speech_recognition as sr
from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from openwakeword.model import Model
from pydantic import BaseModel

from companion import activity
from companion.audio_utils import WAKE_WORD_CHUNK_SAMPLES, WAKE_WORD_SAMPLE_RATE, play_wav_bytes
from companion.config import get_settings
from companion.tools.approval import parse_approval

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.wake_word")

settings = get_settings()

_state = {"model": None, "running": False, "last_score": 0.0, "wake_count": 0}

# Spoken yes/no approvals (issue #3): the wake loop pauses wake detection,
# speaks the prompt, records one word, transcribes it, and answers.
_listen_lock = threading.Lock()
_pending_listen: dict | None = None


def _listen_peek() -> dict | None:
    with _listen_lock:
        return _pending_listen


def _load_model() -> Model:
    if settings.wake_word_download_models:
        import openwakeword.utils

        openwakeword.utils.download_models()
    model_path = str(settings.resolve_path(settings.wake_word_model_path))
    log.info("Loading openWakeWord model from %s ...", model_path)
    model = Model(
        wakeword_models=[model_path],
        inference_framework=settings.wake_word_inference_framework,
    )
    log.info("openWakeWord model loaded. Labels: %s", list(model.models.keys()))
    return model


def _record_utterance(recognizer: sr.Recognizer, capture_stream) -> bytes | None:
    """Capture one spoken phrase as WAV bytes.

    The wake-word capture stream is paused while the recorder owns the
    microphone, then resumed afterwards.
    """
    capture_stream.stop_stream()
    try:
        with sr.Microphone(device_index=settings.microphone_device_index) as source:
            recognizer.adjust_for_ambient_noise(
                source, duration=settings.ambient_noise_calibration_seconds
            )
            log.info("Wake word detected — listening for phrase...")
            activity.set_state("listening")
            try:
                audio = recognizer.listen(
                    source,
                    timeout=settings.record_timeout_seconds,
                    phrase_time_limit=settings.phrase_time_limit_seconds,
                )
            except sr.WaitTimeoutError:
                log.info("No speech detected before timeout; resuming wake word loop.")
                return None
        return audio.get_wav_data()
    finally:
        capture_stream.start_stream()


def _forward_utterance(wav_bytes: bytes) -> None:
    url = f"{settings.orchestrator_url}/v1/utterance"
    try:
        with httpx.Client(timeout=settings.service_timeout_seconds) as client:
            response = client.post(url, content=wav_bytes, headers={"Content-Type": "audio/wav"})
            response.raise_for_status()
            payload = response.json()
            log.info("Assistant replied: %s", payload.get("reply", payload))
    except Exception as exc:  # noqa: BLE001 — the wake loop must survive service outages
        log.error("Forwarding utterance to orchestrator failed: %s", exc)


def _speak_prompt(text: str) -> None:
    with httpx.Client(timeout=settings.service_timeout_seconds) as client:
        response = client.post(f"{settings.tts_url}/synthesize", json={"text": text})
        response.raise_for_status()
        play_wav_bytes(response.content)


def _transcribe(wav_bytes: bytes) -> str:
    with httpx.Client(timeout=settings.service_timeout_seconds) as client:
        response = client.post(
            f"{settings.stt_url}/transcribe",
            files={"audio": ("audio.wav", wav_bytes, "audio/wav")},
        )
        response.raise_for_status()
        return str(response.json().get("text", ""))


def _ask_yes_no(recognizer: sr.Recognizer, capture_stream, prompt: str) -> str:
    """Speak a yes/no prompt and capture one spoken answer. Anything that
    isn't an unmistakable yes is a denial (fail closed)."""
    activity.set_state("speaking")
    try:
        _speak_prompt(prompt)
    except Exception as exc:  # noqa: BLE001 — TTS outage: keep going, ask on console
        log.error("Approval prompt playback failed: %s", exc)
    wav = _record_utterance(recognizer, capture_stream)
    if not wav:
        return "no"
    activity.set_state("thinking")
    try:
        text = _transcribe(wav)
    except Exception as exc:  # noqa: BLE001 — STT outage means denial
        log.error("Approval transcription failed: %s", exc)
        return "no"
    log.info("Approval answer: %r", text)
    return parse_approval(text) or "no"


def _handle_listen_slot(recognizer: sr.Recognizer, capture_stream, slot: dict) -> None:
    if time.monotonic() > slot["deadline"]:
        slot["answer"] = "timeout"
        slot["done"].set()
        return
    try:
        slot["answer"] = _ask_yes_no(recognizer, capture_stream, slot["prompt"])
    except Exception as exc:  # noqa: BLE001 — the wake loop must survive
        log.exception("Spoken approval failed")
        slot["answer"] = "unavailable"
        del exc
    slot["done"].set()


def _do_listen(prompt: str, timeout_seconds: float) -> dict:
    global _pending_listen
    with _listen_lock:
        if _pending_listen is not None:
            return {"answer": "unavailable", "reason": "another listen in progress"}
        if not _state["running"]:
            return {"answer": "unavailable", "reason": "wake loop not running"}
        slot = {
            "prompt": str(prompt),
            "answer": None,
            "done": threading.Event(),
            "deadline": time.monotonic() + float(timeout_seconds),
        }
        _pending_listen = slot
    got = slot["done"].wait(float(timeout_seconds) + 2.0)
    with _listen_lock:
        if _pending_listen is slot:
            _pending_listen = None
    if not got:
        return {"answer": "timeout"}
    return {"answer": slot["answer"] or "no"}


def _wake_loop(stop_event: threading.Event) -> None:
    recognizer = sr.Recognizer()
    model = _state["model"]
    pa = pyaudio.PyAudio()
    stream = None
    try:
        stream = pa.open(
            rate=WAKE_WORD_SAMPLE_RATE,
            channels=1,
            format=pyaudio.paInt16,
            input=True,
            frames_per_buffer=WAKE_WORD_CHUNK_SAMPLES,
        )
        _state["running"] = True
        activity.set_state("idle")
        log.info(
            "Voice assistant is running... Listening for wake word '%s' (threshold %.2f).",
            settings.wake_word_label,
            settings.wake_word_threshold,
        )
        predict_failures = 0
        while not stop_event.is_set():
            slot = _listen_peek()
            if slot is not None:
                _handle_listen_slot(recognizer, stream, slot)
            chunk = stream.read(WAKE_WORD_CHUNK_SAMPLES, exception_on_overflow=False)
            try:
                prediction = model.predict(np.frombuffer(chunk, dtype=np.int16))
                predict_failures = 0
            except Exception:  # noqa: BLE001 — keep the loop alive for transient hiccups
                predict_failures += 1
                if predict_failures >= 3:
                    log.exception(
                        "Wake-word model rejected the audio input repeatedly. If "
                        "WAKE_WORD_MODEL_PATH points at an openwakeword v0.1-era "
                        "model (input shape (1, 204, 40)), it is incompatible with "
                        "the v0.2.x runtime — retrain with the official notebook or "
                        "use a pretrained v0.2 .onnx (see docs/ASSET_SETUP.md). "
                        "Stopping the wake loop; the rest of the service stays up."
                    )
                    break
                continue
            score = float(prediction.get(settings.wake_word_label, 0.0))
            _state["last_score"] = score
            if score > settings.wake_word_threshold:
                _state["wake_count"] += 1
                model.reset()
                wav = _record_utterance(recognizer, stream)
                if wav:
                    activity.set_state("thinking")
                    _forward_utterance(wav)
                activity.set_state("idle")
                log.info("Returning to wake word listening mode.")
    except OSError as exc:
        log.error("Microphone error: %s", exc)
    except Exception:  # noqa: BLE001 — surface unexpected loop deaths with context
        log.exception("Wake loop crashed")
    finally:
        _state["running"] = False
        if stream is not None:
            if stream.is_active():
                stream.stop_stream()
            stream.close()
        pa.terminate()


@asynccontextmanager
async def lifespan(app: FastAPI):
    activity.start_from_settings(settings)
    _state["model"] = _load_model()
    stop_event = threading.Event()
    thread = threading.Thread(target=_wake_loop, args=(stop_event,), daemon=True, name="wake-loop")
    thread.start()
    yield
    stop_event.set()
    thread.join(timeout=5)
    activity.stop()


app = FastAPI(title="Companion Wake Word Service", version="0.2", lifespan=lifespan)


@app.get("/health")
def health():
    return {
        "status": "ok" if _state["model"] is not None else "loading",
        "wake_loop_running": _state["running"],
        "wake_word_label": settings.wake_word_label,
        "threshold": settings.wake_word_threshold,
        "last_score": _state["last_score"],
        "wake_count": _state["wake_count"],
        "orchestrator_url": settings.orchestrator_url,
    }


class ListenRequest(BaseModel):
    prompt_text: str = "Is that okay? Please say yes or no."
    timeout_seconds: float = 30.0


@app.post("/listen")
async def listen(request: ListenRequest):
    """Spoken yes/no capture for tool approvals (issue #3 AC3).

    Answers: "yes" | "no" | "timeout" | "unavailable" (mic busy / loop down).
    """
    return await run_in_threadpool(_do_listen, request.prompt_text, request.timeout_seconds)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.wake_word_host, port=settings.wake_word_port)
