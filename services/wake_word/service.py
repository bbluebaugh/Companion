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
from contextlib import asynccontextmanager

import httpx
import numpy as np
import pyaudio
import speech_recognition as sr
from fastapi import FastAPI
from openwakeword.model import Model

from companion import activity
from companion.audio_utils import WAKE_WORD_CHUNK_SAMPLES, WAKE_WORD_SAMPLE_RATE
from companion.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s: %(message)s")
log = logging.getLogger("companion.wake_word")

settings = get_settings()

_state = {"model": None, "running": False, "last_score": 0.0, "wake_count": 0}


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
        while not stop_event.is_set():
            chunk = stream.read(WAKE_WORD_CHUNK_SAMPLES, exception_on_overflow=False)
            prediction = model.predict(np.frombuffer(chunk, dtype=np.int16))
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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.wake_word_host, port=settings.wake_word_port)
