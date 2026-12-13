---
title: Companion architecture
description: The five microservices, their contracts, and the tool harness.
tags: companion, architecture, services, tools
updated: 2026-12-13
source: services/ and companion/
---
# Companion architecture

Five FastAPI services, each independently restartable, joined by HTTP:

- orchestrator :8100 — owns the pipeline lock, the agentic tool loop, and
  speaking; `POST /v1/utterance` runs transcript → LLM → TTS.
- wake_word :8101 — openWakeWord detection, mic capture, and the
  `POST /listen` spoken yes/no channel used for approvals.
- stt :8102 — whisper.cpp transcription.
- llm :8103 — `/chat` (plain) and `/chat/tools` (two-phase agentic rounds:
  start with a message, continue with tool results) against any
  OpenAI-compatible endpoint; persona templates come from
  `companion/templates/` (`CONTEXT_TEMPLATES`, `EMOTION_TAG_STYLE`).
- tts :8104 — `TTS_ENGINE=coqui|audiocpp`; emotion contract `[[emotion:name]]`.

Tool harness (issue #3): `companion/tools/` registry with risk levels
low/medium/high; `HARNESS_MODE=chat|approval|auto`; fs tools are sandboxed to
`TOOL_FS_ROOTS`; app launches need `TOOL_APP_ALLOWLIST`; tool arguments and
raw results never reach the voice. This knowledge bundle is exposed to the
model through `knowledge.search` / `knowledge.read` / `knowledge.list`.
