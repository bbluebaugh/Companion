"""Unit tests for the audio.cpp backend helpers (issue #2)."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from companion.audiocpp import EMOTION_INSTRUCT_MAP, TTS_ENGINES, build_speech_request
from companion.config import Settings


def _settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


class TestBuildSpeechRequest:
    def test_minimal_payload(self):
        payload = build_speech_request("Hello there.", model_id="xtts")
        assert payload["model"] == "xtts"
        assert payload["input"] == "Hello there."
        assert payload["response_format"] == "wav"
        assert payload["options"] == {"language": "en"}
        assert "voice" not in payload
        assert "voice_ref" not in payload

    def test_voice_preset_and_voice_ref_are_independent(self):
        with_ref = build_speech_request("x", model_id="m", voice_ref="C:/v.wav")
        assert with_ref["voice_ref"] == "C:/v.wav"
        with_preset = build_speech_request("x", model_id="m", voice="anna")
        assert with_preset["voice"] == "anna"
        assert "voice_ref" not in with_preset

    def test_generation_options(self):
        payload = build_speech_request(
            "x", model_id="m", language="de", temperature=0.9, seed=7, max_mel_tokens=512
        )
        opts = payload["options"]
        assert opts == {
            "language": "de",
            "temperature": 0.9,
            "seed": 7,
            "max_mel_tokens": 512,
        }

    def test_instruct_emotions_opt_in(self):
        off = build_speech_request("x", model_id="m", emotion="happy")
        assert "instruct" not in off["options"]
        on = build_speech_request("x", model_id="m", emotion="happy", instruct_emotions=True)
        assert on["options"]["instruct"] == EMOTION_INSTRUCT_MAP["happy"]

    def test_unknown_emotion_is_ignored(self):
        payload = build_speech_request(
            "x", model_id="m", emotion="elated", instruct_emotions=True
        )
        assert "instruct" not in payload["options"]

    def test_extra_options_merge_last(self):
        payload = build_speech_request(
            "x", model_id="m", temperature=0.5, extra_options={"temperature": 0.8, "top_p": 0.9}
        )
        assert payload["options"]["temperature"] == 0.8
        assert payload["options"]["top_p"] == 0.9


class TestEngineConfig:
    def test_defaults(self):
        s = _settings()
        assert s.tts_engine == "coqui"
        assert s.audio_cpp_base_url == "http://127.0.0.1:8080/v1"
        assert s.audio_cpp_model_id == "xtts"
        assert s.audio_cpp_instruct_emotions is False

    def test_engine_normalized(self):
        assert _settings(tts_engine=" AudioCpp ").tts_engine == "audiocpp"
        assert _settings(tts_engine="coqui").tts_engine == "coqui"

    def test_bad_engine_rejected(self):
        with pytest.raises(ValidationError):
            _settings(tts_engine="espeak")

    def test_empty_optional_numbers_are_none(self):
        s = _settings(audio_cpp_seed="", audio_cpp_max_mel_tokens="")
        assert s.audio_cpp_seed is None
        assert s.audio_cpp_max_mel_tokens is None

    def test_engines_tuple(self):
        assert TTS_ENGINES == ("coqui", "audiocpp")
