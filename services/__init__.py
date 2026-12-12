"""Companion microservices package.

Each subpackage is an independently runnable FastAPI service:

- ``services.wake_word``     — microphone capture + wake word detection (8101)
- ``services.stt``           — speech-to-text (8102)
- ``services.llm``           — chat via an OpenAI-compatible endpoint (8103)
- ``services.tts``           — XTTS-v2 text-to-speech (8104)
- ``services.orchestrator``  — pipeline glue + speaker playback (8100)
"""
