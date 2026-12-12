"""Dependency-light tests for companion.config (runs in CI: pydantic-settings only)."""
import tempfile
from pathlib import Path

from companion.config import REPO_ROOT, Settings, get_settings


def make_settings(**overrides):
    """Settings without the local .env file, so tests are deterministic."""
    return Settings(_env_file=None, **overrides)


def test_defaults_match_v02_behaviour():
    s = make_settings()
    assert s.wake_word_label == "leer-uh"
    assert s.wake_word_threshold == 0.5
    assert s.stt_engine == "google"
    assert s.llm_base_url == "http://localhost:11434/v1"
    assert s.llm_model == "mistral-nemo:12b"
    assert s.tts_model_name.endswith("xtts_v2")
    assert (s.orchestrator_port, s.wake_word_port, s.stt_port) == (8100, 8101, 8102)
    assert (s.llm_service_port, s.tts_port) == (8103, 8104)


def test_env_var_override(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "override-model")
    monkeypatch.setenv("WAKE_WORD_THRESHOLD", "0.42")
    s = make_settings()
    assert s.llm_model == "override-model"
    assert s.wake_word_threshold == 0.42


def test_empty_mic_device_is_none():
    assert make_settings(microphone_device_index="").microphone_device_index is None
    assert make_settings(microphone_device_index="3").microphone_device_index == 3


def test_resolve_path():
    s = make_settings()
    assert s.resolve_path("voice_samples/x.wav") == REPO_ROOT / "voice_samples" / "x.wav"
    absolute = Path(tempfile.gettempdir()) / "voice.wav"
    assert s.resolve_path(str(absolute)) == absolute


def test_get_settings_is_cached():
    assert get_settings() is get_settings()
