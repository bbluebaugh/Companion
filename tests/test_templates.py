"""Unit tests for context template loading and prompt composition."""
import pytest
from pydantic import ValidationError

from companion.config import Settings
from companion.templates_init import (
    EMOTION_STYLE_DIRECTIVES,
    compose_system_messages,
    enabled_template_names,
    list_templates,
    load_template,
)


def make_settings(**kwargs):
    return Settings(_env_file=None, **kwargs)


def test_bundled_templates_exist():
    names = list_templates()
    assert "emotion_v1" in names


def test_load_template_content():
    text = load_template("emotion_v1")
    assert "emotion" in text.lower()
    assert len(text) > 100


def test_load_template_missing():
    with pytest.raises(FileNotFoundError):
        load_template("no_such_template_xyz")


def test_enabled_template_names_parsing():
    assert enabled_template_names("emotion_v1, plain_chat ,") == ["emotion_v1", "plain_chat"]
    assert enabled_template_names("") == []
    assert enabled_template_names(None) == []


def test_compose_order_system_then_templates_then_directive():
    settings = make_settings(context_templates="emotion_v1", emotion_tag_style="bracket")
    messages = compose_system_messages(settings)
    assert messages[0]["content"] == settings.llm_system_prompt
    assert messages[1]["content"] == load_template("emotion_v1")
    assert messages[-1]["content"] == EMOTION_STYLE_DIRECTIVES["bracket"]
    assert all(m["role"] == "system" for m in messages)
    assert len(messages) == 3


def test_compose_no_templates_no_directive():
    settings = make_settings(context_templates="", emotion_tag_style="bracket")
    messages = compose_system_messages(settings)
    assert messages == [{"role": "system", "content": settings.llm_system_prompt}]


def test_compose_skips_missing_templates():
    settings = make_settings(context_templates="emotion_v1, ghost_tpl", emotion_tag_style="plain")
    messages = compose_system_messages(settings)
    contents = [m["content"] for m in messages]
    assert load_template("emotion_v1") in contents
    assert all("ghost_tpl" not in c for c in contents)
    assert messages[-1]["content"] == EMOTION_STYLE_DIRECTIVES["plain"]


def test_emotion_tag_style_defaults_and_validation():
    settings = make_settings()
    assert settings.context_templates == ""
    assert settings.emotion_tag_style == "bracket"
    assert make_settings(emotion_tag_style="PLAIN").emotion_tag_style == "plain"
    assert make_settings(emotion_tag_style="Off").emotion_tag_style == "off"
    with pytest.raises(ValidationError):
        make_settings(emotion_tag_style="emoji")
