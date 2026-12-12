"""Unit tests for emotion tag stripping and prosody rewrites."""
from companion.emotion import (
    apply_prosody_rewrites,
    preprocess,
    strip_emotion_tags,
)


def test_strip_leading_tag():
    text, emotion = strip_emotion_tags("[[emotion:happy]] Hello there!")
    assert emotion == "happy"
    assert text == "Hello there!"


def test_strip_no_tag():
    text, emotion = strip_emotion_tags("Just a plain sentence.")
    assert emotion is None
    assert text == "Just a plain sentence."


def test_strip_case_and_spacing():
    text, emotion = strip_emotion_tags("  [[ Emotion :  Happy ]]  Hi  ")
    assert emotion == "happy"
    assert text == "Hi"


def test_tag_on_own_line():
    text, emotion = strip_emotion_tags("[[emotion:tender]]\nI'm here for you.")
    assert emotion == "tender"
    assert text == "I'm here for you."


def test_mid_text_tags_are_stripped_not_interpreted():
    text, emotion = strip_emotion_tags("Hello [[emotion:sad]] there [[emotion:happy]]!")
    assert emotion is None
    assert "[[" not in text
    assert "Hello" in text and "there" in text


def test_rewrite_happy_bangs():
    assert apply_prosody_rewrites("That's great", "happy") == "That's great!"
    assert apply_prosody_rewrites("Yes.", "excited") == "Yes!"
    assert apply_prosody_rewrites("Already loud!", "happy") == "Already loud!"


def test_rewrite_soft_ellipsis():
    assert apply_prosody_rewrites("I'm here", "tender") == "I'm here…"
    assert apply_prosody_rewrites("It's okay.", "sad") == "It's okay…"
    assert apply_prosody_rewrites("It's okay...", "wistful") == "It's okay…"
    assert apply_prosody_rewrites("Really?", "sad") == "Really?"


def test_rewrite_ignores_unknown_emotion():
    assert apply_prosody_rewrites("Neutral text", "calm") == "Neutral text"
    assert apply_prosody_rewrites("", "happy") == ""


def test_preprocess_bracket_strips_and_rewrites():
    text, emotion = preprocess("[[emotion:happy]] That's great", "bracket")
    assert emotion == "happy"
    assert text == "That's great!"


def test_preprocess_plain_never_rewrites():
    text, emotion = preprocess("That's great", "plain")
    assert emotion is None
    assert text == "That's great"


def test_preprocess_off_strips_stray_tags():
    text, emotion = preprocess("[[emotion:happy]] Hello", "off")
    assert "[[" not in text
    assert text == "Hello"
