"""Audio helpers shared by the Companion services.

Conventions across the service boundary:

- Audio crosses HTTP as raw WAV file bytes (``Content-Type: audio/wav``).
- In-process sample audio is 16-bit signed mono (numpy int16).
"""
from __future__ import annotations

import io
import wave

import numpy as np

# openWakeWord expects 16 kHz mono int16, 1280 samples per frame.
WAKE_WORD_SAMPLE_RATE = 16000
WAKE_WORD_CHUNK_SAMPLES = 1280


def pcm_to_wav_bytes(pcm: bytes, sample_rate: int, sample_width: int = 2, channels: int = 1) -> bytes:
    """Wrap raw PCM bytes in a WAV container."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(sample_width)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def wav_bytes_to_pcm(wav_bytes: bytes) -> tuple[bytes, int, int]:
    """Return ``(frames, sample_rate, sample_width)`` from WAV file bytes."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
        return wav.readframes(wav.getnframes()), wav.getframerate(), wav.getsampwidth()


def wav_bytes_to_int16(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode mono 16-bit WAV bytes to a numpy int16 array plus sample rate."""
    frames, sample_rate, sample_width = wav_bytes_to_pcm(wav_bytes)
    if sample_width != 2:
        raise ValueError(f"Expected 16-bit audio, found {sample_width * 8}-bit")
    return np.frombuffer(frames, dtype=np.int16), sample_rate


def float_samples_to_wav_bytes(samples, sample_rate: int) -> bytes:
    """Convert a float waveform (e.g. XTTS-v2 output) to 16-bit mono WAV bytes."""
    audio = np.asarray(samples, dtype=np.float32)
    audio = np.clip(audio, -1.0, 1.0)
    pcm = (audio * 32767).astype(np.int16).tobytes()
    return pcm_to_wav_bytes(pcm, sample_rate)


def play_wav_bytes(wav_bytes: bytes) -> None:
    """Blocking playback of mono WAV bytes on the system default output device."""
    import simpleaudio as sa

    audio, sample_rate = wav_bytes_to_int16(wav_bytes)
    play_obj = sa.play_buffer(audio, 1, 2, sample_rate)
    play_obj.wait_done()
