"""Central configuration for all Companion services.

Settings load from environment variables and an optional ``.env`` file located
at the repository root (see ``.env.example``). Relative file paths (voice
samples, wake word models) are resolved against the repository root so that
services can be started from any working directory.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repository root = the folder that contains the ``companion`` package.
REPO_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """All tunables for every Companion service, loaded from ``.env`` / env vars."""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # Wake word / audio input service (services/wake_word, port 8101)
    # ------------------------------------------------------------------
    wake_word_model_path: str = "./openwakeword_custom/leer-uh.onnx"
    wake_word_label: str = "leer-uh"
    wake_word_threshold: float = 0.5
    wake_word_inference_framework: str = "onnx"
    wake_word_download_models: bool = True
    microphone_device_index: Optional[int] = None
    record_timeout_seconds: float = 5.0
    phrase_time_limit_seconds: float = 10.0
    ambient_noise_calibration_seconds: float = 0.6

    # ------------------------------------------------------------------
    # Speech-to-text service (services/stt, port 8102)
    # ------------------------------------------------------------------
    stt_engine: str = "google"  # "google" (cloud) or "whisper" (local)
    stt_language: str = "en-US"
    whisper_model_size: str = "base.en"

    # ------------------------------------------------------------------
    # LLM service (services/llm, port 8103) - any OpenAI-compatible endpoint
    # ------------------------------------------------------------------
    llm_base_url: str = "http://localhost:11434/v1"  # Ollama's OpenAI API
    llm_api_key: str = "not-needed"
    llm_model: str = "mistral-nemo:12b"
    llm_system_prompt: str = (
        "You are Lyra, a warm and playful digital companion. "
        "Keep replies short, conversational, and natural; they are spoken aloud."
    )
    llm_temperature: float = 0.7
    llm_max_tokens: int = 512
    llm_history_max_turns: int = 20
    llm_timeout_seconds: float = 120.0

    # ------------------------------------------------------------------
    # Context templates + emotion tagging (issue #1)
    # ------------------------------------------------------------------
    # Comma-separated template names from companion/templates/, injected as
    # extra system prompts ("" = none).
    context_templates: str = ""
    # Emotion cue format: "bracket" (model prefixes [[emotion:...]] tags that
    # TTS strips), "plain" (phrasing cues only), "off" (tags suppressed).
    emotion_tag_style: str = "bracket"

    # ------------------------------------------------------------------
    # Text-to-speech service (services/tts, port 8104)
    # ------------------------------------------------------------------
    # "coqui" = in-process Coqui XTTS-v2 (default); "audiocpp" = delegate to
    # a running audio.cpp server (issue #2, see docs in README).
    tts_engine: str = "coqui"
    tts_model_name: str = "tts_models/multilingual/multi-dataset/xtts_v2"
    voice_sample_path: str = "./voice_samples/hailey_voice.wav"
    tts_language: str = "en"
    tts_device: str = "auto"  # "auto", "cuda", or "cpu"

    # ------------------------------------------------------------------
    # audio.cpp backend (issue #2; used when TTS_ENGINE=audiocpp)
    # ------------------------------------------------------------------
    audio_cpp_base_url: str = "http://127.0.0.1:8080/v1"
    audio_cpp_model_id: str = "xtts"  # model id in the audio.cpp server config
    audio_cpp_voice: str = ""  # optional voice preset name; "" = use voice_ref
    audio_cpp_instruct_emotions: bool = False  # map emotion -> "instruct"
    audio_cpp_temperature: float = 0.7
    audio_cpp_seed: Optional[int] = None
    audio_cpp_max_mel_tokens: Optional[int] = None

    # ------------------------------------------------------------------
    # Activity animation (issue #4; terminal line on the wake-word and
    # orchestrator consoles). Style "off" disables it entirely; it only
    # renders on an interactive terminal.
    # ------------------------------------------------------------------
    activity_animation: str = "spinner"  # off|spinner|pixels|orb|net
    activity_fps: float = 10.0
    activity_color: str = "cyan"  # name, #rrggbb, or r,g,b
    activity_width: int = 48

    # ------------------------------------------------------------------
    # Orchestrator (services/orchestrator, port 8100)
    # ------------------------------------------------------------------
    no_speech_reply: str = "Sorry, I didn't catch that. Could you please repeat?"
    llm_error_reply: str = (
        "I'm sorry, I'm having a bit of trouble thinking right now. "
        "Please make sure your model server is running."
    )

    # ------------------------------------------------------------------
    # Service bind addresses (each service's own uvicorn)
    # ------------------------------------------------------------------
    orchestrator_host: str = "127.0.0.1"
    orchestrator_port: int = 8100
    wake_word_host: str = "127.0.0.1"
    wake_word_port: int = 8101
    stt_host: str = "127.0.0.1"
    stt_port: int = 8102
    llm_service_host: str = "127.0.0.1"
    llm_service_port: int = 8103
    tts_host: str = "127.0.0.1"
    tts_port: int = 8104

    # ------------------------------------------------------------------
    # Service base URLs used by callers (point at other hosts to distribute)
    # ------------------------------------------------------------------
    wake_word_url: str = "http://127.0.0.1:8101"
    stt_url: str = "http://127.0.0.1:8102"
    llm_service_url: str = "http://127.0.0.1:8103"
    tts_url: str = "http://127.0.0.1:8104"
    orchestrator_url: str = "http://127.0.0.1:8100"

    # HTTP timeout for inter-service calls (TTS + LLM can be slow on CPU).
    service_timeout_seconds: float = 180.0

    # Empty env values like "MICROPHONE_DEVICE_INDEX=" mean "unset".
    @field_validator(
        "microphone_device_index", "audio_cpp_seed", "audio_cpp_max_mel_tokens", mode="before"
    )
    @classmethod
    def _empty_is_none(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("tts_engine", mode="before")
    @classmethod
    def _validate_tts_engine(cls, value):
        from companion.audiocpp import TTS_ENGINES

        engine = str(value).strip().lower()
        if engine not in TTS_ENGINES:
            raise ValueError(f"TTS_ENGINE must be one of {TTS_ENGINES}, got {value!r}")
        return engine

    @field_validator("emotion_tag_style", mode="before")
    @classmethod
    def _validate_emotion_style(cls, value):
        from companion.emotion import EMOTION_STYLES

        style = str(value).strip().lower()
        if style not in EMOTION_STYLES:
            raise ValueError(f"EMOTION_TAG_STYLE must be one of {EMOTION_STYLES}, got {value!r}")
        return style

    @field_validator("activity_animation", mode="before")
    @classmethod
    def _validate_activity_style(cls, value):
        from companion.activity import STYLES

        style = str(value).strip().lower()
        if style not in ("off", *STYLES):
            raise ValueError(
                f"ACTIVITY_ANIMATION must be off or one of {STYLES}, got {value!r}"
            )
        return style

    @field_validator("activity_color", mode="before")
    @classmethod
    def _validate_activity_color(cls, value):
        from companion.activity import parse_color

        parse_color(str(value))  # raises ValueError on garbage
        return str(value).strip().lower()

    @field_validator("activity_fps", "activity_width", mode="before")
    @classmethod
    def _validate_activity_ranges(cls, value, info):
        number = float(value)
        if info.field_name == "activity_fps" and not (1.0 <= number <= 60.0):
            raise ValueError("ACTIVITY_FPS must be between 1 and 60")
        if info.field_name == "activity_width" and not (10 <= int(number) <= 200):
            raise ValueError("ACTIVITY_WIDTH must be between 10 and 200")
        return value

    def resolve_path(self, value: str) -> Path:
        """Resolve a (possibly relative) configured path against the repo root."""
        path = Path(value).expanduser()
        return path if path.is_absolute() else REPO_ROOT / path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings instance shared by each service."""
    return Settings()
