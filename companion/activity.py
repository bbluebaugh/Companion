"""Optional terminal activity animation (issue #4).

A dependency-free ANSI animator that shows what the harness is doing —
``idle / listening / thinking / speaking / tool:<name>`` — on one dedicated
terminal line, without ever interleaving with log output mid-line.

Styles: ``spinner`` (2D braille), ``pixels`` (block-art equalizer),
``orb`` (truecolor particle orb), ``net`` (neural-net glyph pulse).
``off`` disables everything. The animation only renders on an interactive
terminal (TTY); with ANSI unavailable it falls back to a plain ASCII spinner,
so logs and non-interactive runs are never touched.

Frame rendering is a pure function — ``render_frame(style, state, tick, ...)``
— which keeps the animator trivially testable. Services drive it with
``start_from_settings()`` in their lifespan, ``set_state()`` at pipeline
transitions, and ``stop()`` on shutdown.
"""
from __future__ import annotations

import math
import os
import re
import sys
import threading
import time
from typing import Callable, Dict, Optional, Tuple

Color = Tuple[int, int, int]

STYLES = ("spinner", "pixels", "orb", "net")
# Base states; "tool:<name>" states normalize to the "tool" base.
STATE_BASES = ("idle", "listening", "thinking", "speaking", "tool")

RESET = "\x1b[0m"
_SAVE = "\x1b7"   # save cursor
_RESTORE = "\x1b8"  # restore cursor
_CLEAR_LINE = "\x1b[2K"

# Accent color per state (used when the style is not fully user-colored).
STATE_COLORS: Dict[str, Color] = {
    "idle": (110, 110, 125),
    "listening": (80, 200, 130),
    "thinking": (120, 165, 255),
    "speaking": (255, 175, 90),
    "tool": (255, 120, 200),
}

NAMED_COLORS: Dict[str, Color] = {
    "red": (220, 60, 60),
    "green": (80, 200, 100),
    "yellow": (230, 200, 80),
    "blue": (90, 140, 255),
    "magenta": (230, 90, 230),
    "cyan": (80, 210, 220),
    "white": (235, 235, 235),
    "gray": (140, 140, 140),
    "grey": (140, 140, 140),
    "orange": (255, 160, 70),
    "pink": (255, 130, 170),
    "purple": (170, 110, 240),
}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b[78]")


def parse_color(spec: str) -> Color:
    """Parse "cyan", "#ff8800" or "255,128,0" into an (r, g, b) tuple."""
    spec = str(spec).strip().lower()
    if spec in NAMED_COLORS:
        return NAMED_COLORS[spec]
    if spec.startswith("#"):
        hex_part = spec[1:]
        if len(hex_part) == 3:
            hex_part = "".join(c * 2 for c in hex_part)
        if len(hex_part) == 6 and all(c in "0123456789abcdef" for c in hex_part):
            return tuple(int(hex_part[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        raise ValueError(f"bad hex color {spec!r}")
    parts = spec.replace(" ", "").split(",")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        rgb = tuple(int(p) for p in parts)
        if all(0 <= v <= 255 for v in rgb):
            return rgb  # type: ignore[return-value]
    raise ValueError(f"unknown color {spec!r} (use a name, #rrggbb, or r,g,b)")


def state_base(state: str) -> str:
    """Normalize a state string ("tool:read_file" -> "tool")."""
    base = str(state).strip().lower().split(":", 1)[0]
    return base if base in STATE_BASES else "idle"


def state_label(state: str) -> str:
    """Human label for a state; unknown states pass through as-is."""
    return str(state).strip().lower() or "idle"


def _fg(color: Color) -> str:
    return f"\x1b[38;2;{color[0]};{color[1]};{color[2]}m"


def _mix(a: Color, b: Color, t: float) -> Color:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Style renderers: (tick, width, color, state) -> visible string (no ANSI),
# each with a matching ANSI renderer. Renderers must return <= width chars.
# ---------------------------------------------------------------------------

_SPIN_BRAILLE = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_SPIN_ASCII = "|/-\\"
_BLOCKS = "▁▂▃▄▅▆▇█"


def _frame_spinner(tick: int, width: int, color: Color, state: str, *, ansi: bool) -> str:
    label = state_label(state)
    dot = _SPIN_BRAILLE[tick % len(_SPIN_BRAILLE)]
    plain = f"{dot} {label}"
    if ansi:
        return f"{_fg(color)}{dot}{RESET} {label}"
    return plain


def _frame_pixels(tick: int, width: int, color: Color, state: str, *, ansi: bool) -> str:
    label = state_label(state)
    amplitude = {"idle": 0.15, "listening": 0.5, "thinking": 0.75, "speaking": 1.0, "tool": 0.85}[state_base(state)]
    bars = max(6, min(width - len(label) - 2, 24))
    out = []
    for i in range(bars):
        h = 0.5 + 0.5 * math.sin(tick * 0.6 + i * 0.9 + (tick * 0.13 if state_base(state) in ("thinking", "tool") else 0))
        h *= amplitude
        h += 0.06 * math.sin(tick * 1.7 + i * 2.3)
        level = max(0, min(len(_BLOCKS) - 1, int(h * len(_BLOCKS))))
        out.append(_BLOCKS[level])
    body = "".join(out)
    if ansi:
        lit = _mix(color, (255, 255, 255), 0.15)
        return f"{_fg(color)}{body}{RESET} {label}"
    return f"{body} {label}"


def _frame_orb(tick: int, width: int, color: Color, state: str, *, ansi: bool) -> str:
    label = state_label(state)
    energy = {"idle": 0.3, "listening": 0.7, "thinking": 1.0, "speaking": 0.9, "tool": 1.0}[state_base(state)]
    cols = max(4, min(width - len(label) - 2, 14))  # braille cells are 2x2
    rows = 2
    cells = []
    cx, cy = cols / 2, rows / 2
    radius = min(cols, rows * 2) / 2.4
    for r in range(rows):
        for c in range(cols):
            px, py = c + 0.5, (r + 0.5) * 2
            dx, dy = (px - cx * 2) / 2, (py - cy * 2) / 2
            dist = math.hypot(dx, dy)
            angle = math.atan2(dy, dx)
            wave = 0.55 + 0.45 * math.sin(tick * 0.5 + angle * 3 + dist * 4)
            glow = max(0.0, 1.0 - dist / (radius + 0.6))
            dot = glow * wave * energy
            bits = 0
            if dot > 0.15:
                bits |= 1  # ⠁
            if dot > 0.4:
                bits |= 2
            if dot > 0.65:
                bits |= 8
            if dot > 0.85:
                bits |= 16
            cells.append(chr(0x2800 + bits))
        cells.append(" ")
    body = "".join(cells).rstrip()
    if ansi:
        t = 0.5 + 0.5 * math.sin(tick * 0.4)
        return f"{_fg(_mix(color, (255, 255, 255), t * energy))}{body}{RESET} {label}"
    return f"{body} {label}"


def _frame_net(tick: int, width: int, color: Color, state: str, *, ansi: bool) -> str:
    label = state_label(state)
    nodes = max(4, min(width - len(label) - 2, 10))
    pulse = tick % (2 * (nodes - 1)) if nodes > 1 else 0
    energy = {"idle": 0.2, "listening": 0.6, "thinking": 1.0, "speaking": 0.8, "tool": 1.0}[state_base(state)]
    glyphs = ["◦", "○", "◍", "●"]
    parts = []
    for i in range(nodes):
        level = int(max(0.0, min(1.0, energy * (0.5 + 0.5 * math.sin(tick * 0.8 + i * 1.1)))) * (len(glyphs) - 1))
        edge_pos = pulse if 0 < pulse < 2 * (nodes - 1) else -1
        marker = i == edge_pos // 2 and edge_pos >= 0
        parts.append("◆" if marker else glyphs[level])
        if i < nodes - 1:
            parts.append("─")
    body = "".join(parts)
    if ansi:
        return f"{_fg(color)}{body}{RESET} {label}"
    return f"{body} {label}"


RENDERERS: Dict[str, Callable[..., str]] = {
    "spinner": _frame_spinner,
    "pixels": _frame_pixels,
    "orb": _frame_orb,
    "net": _frame_net,
}


def visible_length(text: str) -> int:
    """Length of a rendered frame ignoring ANSI escapes."""
    return len(ANSI_RE.sub("", text))


def render_frame(
    style: str,
    state: str,
    tick: int,
    *,
    width: int = 48,
    color: Color = (80, 210, 220),
    plain: bool = False,
) -> str:
    """Render one animation frame (pure function).

    Returns a single line padded/trimmed to ``width`` visible characters.
    ``plain=True`` produces no ANSI escapes (legacy consoles / piped output).
    """
    style = str(style).strip().lower()
    if style not in RENDERERS:
        raise ValueError(f"unknown animation style {style!r} (choose from {STYLES})")
    base = state_base(state)
    frame = RENDERERS[style](int(tick), width, color, state, ansi=not plain)
    # State accent for non-ANSI output is the label itself; ANSI renderers
    # already color the glyph part.
    if plain and base in STATE_COLORS:
        accent = STATE_COLORS[base]
        frame = f"{'●' if base != 'idle' else '○'} {frame}"
    if visible_length(frame) > width:
        # Trim visible characters beyond width (labels are short; safety net).
        out, count = [], 0
        for token in re.split(r"(\x1b\[[0-9;]*[A-Za-z])", frame):
            if ANSI_RE.fullmatch(token):
                out.append(token)
            else:
                take = min(len(token), width - count)
                out.append(token[:take])
                count += take
        frame = "".join(out)
    pad = width - visible_length(frame)
    return frame + " " * pad


# ---------------------------------------------------------------------------
# Animator thread
# ---------------------------------------------------------------------------


def supports_ansi(stream) -> bool:
    """True when the stream likely understands ANSI escapes + truecolor."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if sys.platform == "win32":
        # Windows Terminal / modern terminals set these; legacy conhost does
        # not render escapes, so fall back to the plain spinner there.
        return bool(os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM"))
    return True


class ActivityAnimator:
    """Renders the activity line on ``stream`` at ``fps`` frames/second.

    Uses save/restore-cursor so log lines print on their own lines and the
    animation always repaints on its dedicated line. ``attach_logging()``
    installs a filter that clears the animation line before every log record,
    guaranteeing the two never interleave mid-line.
    """

    def __init__(
        self,
        *,
        style: str = "spinner",
        fps: float = 10.0,
        width: int = 48,
        color: Color = (80, 210, 220),
        stream=None,
        plain: Optional[bool] = None,
    ) -> None:
        if style not in RENDERERS:
            raise ValueError(f"unknown animation style {style!r} (choose from {STYLES})")
        if fps <= 0:
            raise ValueError("fps must be > 0")
        self.style = style
        self.fps = float(fps)
        self.width = int(width)
        self.color = color
        self.stream = stream if stream is not None else sys.stderr
        self.plain = (not supports_ansi(self.stream)) if plain is None else plain
        self._state = "idle"
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._tick = 0
        self._running = False

    # -- state -------------------------------------------------------------
    def set_state(self, state: str) -> None:
        with self._lock:
            self._state = state_label(state)

    def get_state(self) -> str:
        with self._lock:
            return self._state

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> bool:
        """Start animating. Returns False (no-op) when not on a TTY."""
        if self._running:
            return True
        try:
            if not self.stream.isatty():
                return False
        except Exception:  # noqa: BLE001 — non-standard streams are treated as off
            return False
        self._stop.clear()
        self._running = True
        if not self.plain:
            self.stream.write(_SAVE)
        self._thread = threading.Thread(target=self._loop, daemon=True, name="activity-anim")
        self._thread.start()
        return True

    def stop(self) -> None:
        """Stop and restore the console. Idempotent."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        if self._running:
            self._clear_line()
            if not self.plain:
                self.stream.write("\x1b[J")  # drop the animation line
        self._running = False
        self._thread = None

    def __enter__(self) -> "ActivityAnimator":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    # -- rendering ---------------------------------------------------------
    def _clear_line(self) -> None:
        if self.plain:
            self.stream.write("\r" + " " * self.width + "\r")
        else:
            self.stream.write(_RESTORE + _CLEAR_LINE)
        self.stream.flush()

    def render_current(self) -> str:
        with self._lock:
            state = self._state
        return render_frame(self.style, state, self._tick, width=self.width, color=self.color, plain=self.plain)

    def paint_now(self) -> str:
        """Paint the current frame to the stream immediately (no ANSI init)."""
        frame = self.render_current()
        if self.plain:
            self.stream.write("\r" + frame)
        else:
            self.stream.write(_RESTORE + _CLEAR_LINE + frame)
        self.stream.flush()
        return frame

    def _loop(self) -> None:
        interval = 1.0 / self.fps
        while not self._stop.wait(interval):
            self._tick += 1
            self.paint_now()

    # -- logging integration ----------------------------------------------
    def attach_logging(self, logger=None) -> None:
        """Clear the animation line right before every log record is emitted."""
        import logging

        animator = self

        class _ClearFilter(logging.Filter):
            def filter(self, record):  # noqa: A003 - logging API name
                if animator._running:
                    animator._clear_line()
                return True

        target = logging.getLogger() if logger is None else logger
        target.addFilter(_ClearFilter())


# ---------------------------------------------------------------------------
# Module-level convenience API (one animator per process)
# ---------------------------------------------------------------------------

_animator: Optional[ActivityAnimator] = None
_animator_lock = threading.Lock()


def start_from_settings(settings, stream=None) -> Optional[ActivityAnimator]:
    """Start the process animator from Settings. None when disabled/non-TTY."""
    global _animator
    style = getattr(settings, "activity_animation", "off")
    if str(style).strip().lower() == "off":
        return None
    animator = ActivityAnimator(
        style=style,
        fps=getattr(settings, "activity_fps", 10),
        width=getattr(settings, "activity_width", 48),
        color=parse_color(getattr(settings, "activity_color", "cyan")),
        stream=stream,
    )
    with _animator_lock:
        if _animator is not None:
            _animator.stop()
        _animator = animator
    if not animator.start():
        with _animator_lock:
            _animator = None
        return None
    animator.attach_logging()
    return animator


def set_state(state: str) -> None:
    """Update the process animator's state (no-op when no animator)."""
    with _animator_lock:
        animator = _animator
    if animator is not None:
        animator.set_state(state)


def stop() -> None:
    global _animator
    with _animator_lock:
        animator, _animator = _animator, None
    if animator is not None:
        animator.stop()
