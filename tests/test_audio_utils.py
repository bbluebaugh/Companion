"""Dependency-light tests for companion.audio_utils (numpy + stdlib wave only)."""
import struct

import pytest

from companion.audio_utils import (
    WAKE_WORD_CHUNK_SAMPLES,
    WAKE_WORD_SAMPLE_RATE,
    float_samples_to_wav_bytes,
    pcm_to_wav_bytes,
    wav_bytes_to_int16,
    wav_bytes_to_pcm,
)

SAMPLES = (0, 1000, -1000, 32767, -32768)


def pcm16(samples):
    return struct.pack(f"<{len(samples)}h", *samples)


def test_pcm_wav_roundtrip():
    frames = pcm16(SAMPLES)
    wav = pcm_to_wav_bytes(frames, WAKE_WORD_SAMPLE_RATE)
    back, rate, width = wav_bytes_to_pcm(wav)
    assert back == frames
    assert rate == WAKE_WORD_SAMPLE_RATE
    assert width == 2


def test_wav_bytes_to_int16_values():
    wav = pcm_to_wav_bytes(pcm16(SAMPLES), 22050)
    audio, rate = wav_bytes_to_int16(wav)
    assert rate == 22050
    assert audio.tolist() == list(SAMPLES)


def test_non_16bit_rejected():
    wav8 = pcm_to_wav_bytes(b"\x00" * 8, 16000, sample_width=1)
    with pytest.raises(ValueError):
        wav_bytes_to_int16(wav8)


def test_float_conversion_clips():
    wav = float_samples_to_wav_bytes([2.0, -2.0, 0.5, 0.0], 22050)
    audio, rate = wav_bytes_to_int16(wav)
    assert rate == 22050
    assert audio[0] == 32767
    assert audio[1] == -32767
    assert abs(int(audio[2]) - 16383) <= 1
    assert audio[3] == 0


def test_wake_word_constants():
    assert WAKE_WORD_SAMPLE_RATE == 16000
    assert WAKE_WORD_CHUNK_SAMPLES == 1280
