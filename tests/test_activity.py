"""Tests for the activity animation module (issue #4)."""
from __future__ import annotations

import io

import pytest
from pydantic import ValidationError

from companion import activity
from companion.config import Settings
from companion.activity import (
    ActivityAnimator,
    RENDERERS,
    STYLES,
    parse_color,
    render_frame,
    state_base,
    visible_length,
)


# ---------------------------------------------------------------------------
# Style registry + pure frame rendering
# ---------------------------------------------------------------------------

def test_style_registry_has_all_four_styles():
    assert set(RENDERERS) == {"spinner", "pixels", "orb", "net"}
    assert set(STYLES) == set(RENDERERS)


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("state", ["idle", "listening", "thinking", "speaking", "tool:read_file"])
def test_render_frame_all_styles_and_states(style, state):
    frame = render_frame(style, state, tick=7, width=48, color=(80, 210, 220))
    assert frame.strip()
    assert visible_length(frame) <= 48


@pytest.mark.parametrize("style", STYLES)
def test_render_frame_is_deterministic(style):
    a = render_frame(style, "thinking", 42, width=40)
    b = render_frame(style, "thinking", 42, width=40)
    assert a == b


@pytest.mark.parametrize("style", STYLES)
def test_render_frame_plain_has_no_ansi(style):
    frame = render_frame(style, "speaking", 3, width=48, plain=True)
    assert "\x1b" not in frame
    assert visible_length(frame) <= 48


def test_render_frame_ansi_contains_truecolor():
    frame = render_frame("spinner", "thinking", 1, width=40, color=(1, 2, 3))
    assert "\x1b[38;2;1;2;3m" in frame


def test_render_frame_pads_to_width():
    assert visible_length(render_frame("spinner", "idle", 0, width=60)) == 60


def test_render_frame_unknown_style_raises():
    with pytest.raises(ValueError):
        render_frame("dodecahedron", "idle", 0)


def test_states_vary_over_ticks():
    frames = {render_frame("pixels", "speaking", t, width=40) for t in range(8)}
    assert len(frames) > 1


# ---------------------------------------------------------------------------
# State normalization + colors
# ---------------------------------------------------------------------------

def test_state_base_normalizes_tool_states():
    assert state_base("tool:read_file") == "tool"
    assert state_base("Thinking") == "thinking"
    assert state_base("banana") == "idle"


def test_parse_color_forms():
    assert parse_color("cyan") == activity.NAMED_COLORS["cyan"]
    assert parse_color("#ff8800") == (255, 136, 0)
    assert parse_color("#abc") == (170, 187, 204)
    assert parse_color("255, 128, 0") == (255, 128, 0)


@pytest.mark.parametrize("spec", ["bogus", "#gg0011", "#12345", "300,0,0", "1,2"])
def test_parse_color_rejects_garbage(spec):
    with pytest.raises(ValueError):
        parse_color(spec)


# ---------------------------------------------------------------------------
# Animator lifecycle (no thread spam: render manually, threads started only
# against a fake TTY stream and stopped immediately)
# ---------------------------------------------------------------------------


class FakeTTY(io.StringIO):
    def isatty(self):  # noqa: D102
        return True


def test_animator_rejects_unknown_style():
    with pytest.raises(ValueError):
        ActivityAnimator(style="hologram")


def test_animator_set_get_state():
    anim = ActivityAnimator(style="net", stream=io.StringIO(), plain=True)
    anim.set_state("tool:run_cmd")
    assert anim.get_state() == "tool:run_cmd"


def test_animator_noop_on_non_tty():
    anim = ActivityAnimator(style="spinner", stream=io.StringIO(), plain=True)
    assert anim.start() is False
    anim.stop()  # idempotent, must not raise
    anim.stop()


def test_animator_renders_frames_to_fake_tty():
    stream = FakeTTY()
    anim = ActivityAnimator(style="spinner", fps=30, width=20, stream=stream, plain=True)
    assert anim.start() is True
    anim.set_state("thinking")
    anim._tick = 5  # deterministic tick
    frame = anim.paint_now()
    anim.stop()
    assert visible_length(frame) == 20
    output = stream.getvalue()
    assert "thinking" in output  # painted on the stream


def test_animator_start_stop_idempotent_on_tty():
    stream = FakeTTY()
    with ActivityAnimator(style="orb", fps=60, width=30, stream=stream, plain=True) as anim:
        anim.set_state("speaking")
    anim.stop()
    anim.stop()


def test_module_set_state_without_animator_is_noop():
    activity.stop()
    activity.set_state("thinking")  # must not raise


def test_start_from_settings_off_returns_none():
    settings = Settings(_env_file=None, activity_animation="off")
    activity.stop()
    assert activity.start_from_settings(settings, stream=io.StringIO()) is None


def test_start_from_settings_non_tty_returns_none():
    settings = Settings(_env_file=None, activity_animation="net")
    activity.stop()
    assert activity.start_from_settings(settings, stream=io.StringIO()) is None
    assert activity._animator is None


# ---------------------------------------------------------------------------
# Settings integration
# ---------------------------------------------------------------------------

def test_activity_defaults():
    settings = Settings(_env_file=None)
    assert settings.activity_animation == "spinner"
    assert settings.activity_fps == 10.0
    assert settings.activity_color == "cyan"
    assert settings.activity_width == 48


def test_activity_style_normalized_and_case_insensitive():
    assert Settings(_env_file=None, activity_animation=" Pixels ").activity_animation == "pixels"
    assert Settings(_env_file=None, activity_animation="OFF").activity_animation == "off"


def test_activity_style_rejects_unknown():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, activity_animation="hologram")


def test_activity_color_validated():
    assert Settings(_env_file=None, activity_color="#FF8800").activity_color == "#ff8800"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, activity_color="chartreuse-ish")


@pytest.mark.parametrize("fps", ["0", "61"])
def test_activity_fps_range(fps):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, activity_fps=fps)


@pytest.mark.parametrize("width", ["4", "201"])
def test_activity_width_range(width):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, activity_width=width)
