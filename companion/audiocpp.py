"""Client-side helpers for the audio.cpp TTS backend (issue #2).

`audio.cpp <https://github.com/0xShug0/audio.cpp>`_ runs as a standalone
server and exposes an OpenAI-compatible ``POST {base}/audio/speech`` endpoint
that returns complete audio (WAV by default). The XTTS v2 port (family
``xtts_v2``) speaks with a reference WAV for voice cloning.

This module builds request payloads so ``services/tts`` stays thin and the
mapping (including emotion -> instruct, when the model supports it) is
unit-testable without a running audio.cpp server.
"""
from __future__ import annotations

TTS_ENGINES = ("coqui", "audiocpp")

# Emotion names from the issue #1 vocabulary mapped to instruct text for
# instruction-conditioned models. The audio.cpp XTTS v2 port has *no* instruct
# input (emotion tags there are plain text), so this mapping is only applied
# when AUDIOCPP_INSTRUCT_EMOTIONS=true and the configured model family accepts
# an "instruct" request option.
EMOTION_INSTRUCT_MAP: dict[str, str] = {
    "happy": "Speak in a warm, cheerful, upbeat voice.",
    "excited": "Speak with high energy and excitement.",
    "playful": "Speak in a light, playful, teasing tone.",
    "amused": "Speak with gentle amusement, like holding back a laugh.",
    "tender": "Speak softly and tenderly.",
    "soft": "Speak very softly and gently.",
    "sad": "Speak slowly, in a sad, subdued voice.",
    "wistful": "Speak in a soft, wistful, nostalgic tone.",
    "calm": "Speak in a calm, steady, relaxed voice.",
    "neutral": "Speak in an even, neutral tone.",
    "angry": "Speak sharply, with restrained anger.",
    "frustrated": "Speak with irritation and frustration.",
}


def build_speech_request(
    text: str,
    *,
    model_id: str,
    language: str = "en",
    voice: str | None = None,
    voice_ref: str | None = None,
    emotion: str | None = None,
    instruct_emotions: bool = False,
    temperature: float | None = None,
    seed: int | None = None,
    max_mel_tokens: int | None = None,
    extra_options: dict | None = None,
) -> dict:
    """Build the JSON payload for ``POST {base}/audio/speech``.

    ``voice`` selects a voice preset registered in the audio.cpp server
    config; ``voice_ref`` is an absolute path to a reference WAV readable by
    the audio.cpp server process (voice cloning without a preset). Model
    request options (language, temperature, seed, ...) go under ``options``.
    Emotion tags must already be stripped from ``text`` by the caller
    (companion.emotion.preprocess); ``emotion`` carries the parsed name.
    """
    payload: dict = {"model": model_id, "input": text, "response_format": "wav"}
    if voice:
        payload["voice"] = voice
    if voice_ref:
        payload["voice_ref"] = voice_ref
    options: dict = {"language": language}
    if temperature is not None:
        options["temperature"] = temperature
    if seed is not None:
        options["seed"] = seed
    if max_mel_tokens is not None:
        options["max_mel_tokens"] = max_mel_tokens
    if instruct_emotions and emotion:
        instruct = EMOTION_INSTRUCT_MAP.get(emotion.lower())
        if instruct:
            options["instruct"] = instruct
    if extra_options:
        options.update(extra_options)
    payload["options"] = options
    return payload
