"""Spoken yes/no approval parsing (issue #3 AC3)."""
from __future__ import annotations

from typing import Optional

YES_WORDS = {
    "yes", "yeah", "yep", "yep.", "yup", "sure", "ok", "okay", "do", "do it",
    "go", "go ahead", "do it.", "affirmative", "please", "yes do", "absolutely",
    "definitely", "proceed", "confirm",
}
NO_WORDS = {
    "no", "nope", "nah", "stop", "cancel", "deny", "denied", "negative",
    "don't", "do not", "dont", "no thanks", "not now", "abort", "never",
}


def parse_approval(text: Optional[str]) -> Optional[str]:
    """Map a transcript to "yes" / "no"; None when neither matches."""
    normalized = " ".join(str(text or "").lower().strip(" .!?,;:'\"").split())
    if not normalized:
        return None
    if normalized in YES_WORDS or normalized.split() and normalized.split()[0] in {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "affirmative", "absolutely", "proceed", "confirm"}:
        return "yes"
    if normalized in NO_WORDS or normalized.split() and normalized.split()[0] in {"no", "nope", "nah", "stop", "cancel", "deny", "negative", "dont", "abort"}:
        return "no"
    return None
