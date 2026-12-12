"""Emotion tag handling for Companion replies.

The LLM can prefix replies with a machine-readable emotion tag (format
``[[emotion:happy]]``) when the emotion template is enabled with
``EMOTION_TAG_STYLE=bracket``. Downstream, the TTS service strips the tag
speech must never read it aloud) and maps the detected emotion to light,
prosody-friendly punctuation cues. XTTS-v2 has no native emotion API, so the
mapping is intentionally lossy (see docs/EMOTION_EVAL.md).
"""
from __future__ import annotations

import re

#: Valid values for ``Settings.emotion_tag_style``.
EMOTION_STYLES = ("bracket", "plain", "off")

_LEADING_TAG_RE = re.compile(
    r"^\s*\[\[\s*emotion\s*:\s*([a-zA-Z][a-zA-Z0-9 _-]{0,31}?)\s*\]\]\s*",
    re.IGNORECASE,
)
_ANY_TAG_RE = re.compile(r"\[\[\s*emotion\s*:[^\]\n]{1,48}\]\]", re.IGNORECASE)

#: Emotion -> preferred closing punctuation, used for light prosody rewrites.
PROSODY_CUES = {
    "happy": "!",
    "excited": "!",
    "playful": "!",
    "amused": "!",
    "angry": "!",
    "frustrated": "!",
    "sad": "…",
    "tender": "…",
    "soft": "…",
    "wistful": "…",
    "sleepy": "…",
}


def strip_emotion_tags(text: str) -> tuple[str, str | None]:
    """Remove emotion tags from ``text``.

    Returns ``(clean_text, emotion)`` where ``emotion`` is the lowercased name
    from the leading tag, if one was present. Tags anywhere in the text are
    removed so they can never be spoken; only a leading tag is interpreted.
    """
    emotion = None
    match = _LEADING_TAG_RE.match(text)
    if match:
        emotion = match.group(1).strip().lower()
        text = text[match.end() :]
    text = _ANY_TAG_RE.sub("", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip(), emotion


def apply_prosody_rewrites(text: str, emotion: str | None) -> str:
    """Nudge sentence-ending punctuation toward the detected emotion.

    Exclamation for energised emotions, an ellipsis for soft ones; anything
    that already carries expressive punctuation is left alone.
    """
    if not text:
        return text
    cue = PROSODY_CUES.get((emotion or "").lower())
    if not cue:
        return text
    if text.endswith(cue):
        return text
    if cue == "!":
        if text.endswith("."):
            return text[:-1] + "!"
    elif cue == "…":
        if text.endswith("..."):
            return text[:-3] + "…"
        if text.endswith("."):
            return text[:-1] + "…"
    if text[-1].isalnum() or text[-1] in ',)"':
        return text + cue
    return text


def preprocess(text: str, style: str) -> tuple[str, str | None]:
    """Full TTS-side pipeline: strip tags, then (for ``bracket``) rewrite prosody.

    ``plain`` and ``off`` strip stray tags for safety but never rewrite text.
    """
    clean, emotion = strip_emotion_tags(text)
    if style == "bracket" and emotion:
        clean = apply_prosody_rewrites(clean, emotion)
    return clean, emotion
