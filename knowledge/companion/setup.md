---
title: Companion setup
description: What a fresh machine needs to run Companion.
tags: companion, setup, env
updated: 2026-12-13
source: README + docs/ASSET_SETUP.md
---
# Companion setup

1. Python 3.10+ venv, `pip install -r requirements.txt`.
2. Copy `.env.example` to `.env`; set `LLM_BASE_URL` (and `LLM_MODEL`; a
   tool-capable model like qwen2.5 unlocks the harness), `STT_MODEL`,
   `TTS_ENGINE` (coqui default; `audiocpp` needs `scripts/get_audiocpp.ps1`).
3. Recreate personal assets per `docs/ASSET_SETUP.md` (voice sample, custom
   wake word).
4. Start services (`python scripts/run_all.py`), then
   `python scripts/benchmark.py` to verify the chain.
5. For the tool harness: pick `HARNESS_MODE`, make the `TOOL_FS_ROOTS`
   folder (default `workspace_tools/`), optionally set
   `TOOL_APP_ALLOWLIST` and `TOOL_WEB_SEARCH=true`.
6. Knowledge base: the `knowledge/` folder activates the `knowledge.*` tools;
   point `KNOWLEDGE_DIR` at any ICM bundle.
