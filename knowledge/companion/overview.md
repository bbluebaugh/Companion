---
title: Companion overview
description: What the Companion voice assistant is and what it does end to end.
tags: companion, overview, voice
updated: 2026-12-13
source: repo README + services/
---
# Companion overview

Companion is a self-hosted voice assistant. Say a wake word (openWakeWord),
speak, and it answers out loud. The pipeline: microphone → wake word →
speech-to-text (whisper.cpp) → LLM (any OpenAI-compatible server) →
text-to-speech (XTTS-v2/coqui or audio-cpp) → speaker.

It runs as five local FastAPI services: orchestrator (8100), wake word
(8101), STT (8102), LLM (8103), TTS (8104). The persona's name is Lyra;
replies can carry `[[emotion:name]]` tags that the TTS layer styles.

Modes: `chat` (conversation), `approval` (the assistant asks spoken yes/no
before each tool action), `auto` (low/medium-risk tools run on their own,
with a plan read out once). Config lives in `.env`; see the repo README.
