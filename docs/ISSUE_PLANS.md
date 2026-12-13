# Issue Implementation Plans

Companion is a local voice assistant (mic → openWakeWord → STT → LLM → TTS →
speakers) built as five FastAPI microservices (`services/*`, ports 8100–8104).
This document planned the five GitHub enhancement issues, in the order they
were implemented, with research findings and acceptance-criteria mapping.

> **Status (2026-12-13): all five issues shipped.** PRs #7–#11 merged to
> `main`; GitHub issues #1–#5 closed as completed. The plans below are kept
> as the as-built record (each header notes its PR; “Future” notes list
> known follow-ups that were deliberately out of scope).

## Shipped status

| Issue | Shipped | PR | Merge SHA |
| --- | --- | --- | --- |
| (foundation) v0.2 microservices + CI | 2026-12-12 | — (direct) | pre-#7 history |
| #1 Context templates + emotion tagging | 2026-12-12 | [#7](https://github.com/bbluebaugh/Companion/pull/7) | `996ec36` |
| #2 audiocpp in-process TTS | 2026-12-13 | [#8](https://github.com/bbluebaugh/Companion/pull/8) | `8e737f2` |
| #4 Activity animation | 2026-12-13 | [#9](https://github.com/bbluebaugh/Companion/pull/9) | `90ac7ce` |
| #3 Tool harness + approval/auto | 2026-12-13 | [#10](https://github.com/bbluebaugh/Companion/pull/10) | `0eec30a` |
| #5 ICM + portable knowledge dir | 2026-12-13 | [#11](https://github.com/bbluebaugh/Companion/pull/11) | `85b5e94` |

## Working agreements

- **Test workspace:** all feature work happens in a clone at
  `%LOCALAPPDATA%\Temp\companion-work` (the network-share checkout is the user's
  runtime copy, not the build area).
- **Branch flow:** one branch per issue, `feat/issue-N-<slug>`, PR → merge to
  `main` after checks pass.
- **CI:** `.github/workflows/ci.yml` byte-compiles every module and runs the
  lightweight pytest suite (`tests/`), which imports only the `companion`
  package (no audio/GPU deps) so it runs on plain GitHub runners.
- Heavy runtime pieces (microphone, Coqui TTS, GPU models) are verified on the
  user's machine; CI verifies code structure and the dependency-free logic.

## Implementation order

| Order | Issue | Branch | Why here |
| --- | --- | --- | --- |
| 0 | (foundation) v0.2 microservices + CI + tests | `feat/microservices-v02` | Remote `main` is still the v0.1 monolith; every issue builds on v0.2. |
| 1 | #1 Context templates + emotion tagging | `feat/issue-1-context-templates` | Small, self-contained; the template mechanism becomes shared infrastructure for #3/#5, and the emotion format feeds the TTS work in #2. |
| 2 | #2 audiocpp default in-process TTS | `feat/issue-2-audiocpp-tts` | TTS scope is fresh from #1's emotion evaluation; ships the benchmark harness reused later. |
| 3 | #4 Activity animation | `feat/issue-4-activity-animation` | Independent, low-risk UX; its state model (idle/thinking/speaking/tool-work) is consumed by #3's long-running tool loops. |
| 4 | #3 Tool-using harness + approval/auto | `feat/issue-3-tool-harness` | The core architectural step; consumes templates (#1), speech policy (#2), status states (#4). |
| 5 | #5 ICM architecture + shared knowledge dir | `feat/issue-5-icm-knowledge` | Research/integration on top of the harness tools created by #3. |

---

## Issue #1 — Configurable model-context templates with emotion tagging ✅ shipped (PR #7)

**Design.** A template = a named markdown file in `companion/templates/`
(e.g. `emotion_v1.md`). New settings:

- `CONTEXT_TEMPLATES=""` — comma-separated list of enabled template names
  (empty = none; the mechanism is generic for future templates).
- `EMOTION_TAG_STYLE="bracket"` — emotion cue format selector (`bracket`,
  `plain`, `off`).

`services/llm` composes messages as: system prompt → enabled template prompts
(as additional system turns) → history. `services/tts` gains
`strip_emotion_tags`: leading `[[emotion:...]]`-style tags are detected; with
XTTS-v2 (no native emotion API) they are stripped before synthesis and mapped
to prosody-friendly rewrites (documented, lossy by nature).

**Emotion v1 template (draft).** Instructs the model to convey one emotion per
reply via lexical + punctuation cues (short sentences for excitement, ellipses
for tenderness, etc.) and to prefix the reply with a machine-readable tag
`[[emotion:happy]]` that downstream TTS strips.

**Evaluation (acceptance #3).** `scripts/emotion_eval.py`: synthesizes a fixed
sentence set per emotion through the configured TTS backend, writes WAVs +
`docs/EMOTION_EVAL.md` listening checklist. XTTS-v2 conveys emotion mainly
via the speaker reference and text phrasing, so `plain` style (cues only, no
tags) is the expected default; audio.cpp's ported XTTS + Ctrl/emotion control
(from issue #2) provides the richer path — document both.

**Tests.** Unit: template loading, enable/disable, prompt composition order,
tag stripping/escaping.

**Files:** `companion/templates/*`, `companion/templates_init.py` loader,
`companion/config.py`, `services/llm/service.py`, `services/tts/service.py`,
`scripts/emotion_eval.py`, `docs/EMOTION_EVAL.md`, `.env.example`, README.

**Risks:** XTTS emotion ceiling → mitigated by evaluation doc + #2 backend;
over-styled prose → template keeps instructions minimal, easy to disable.

---

## Issue #2 — audiocpp as default in-process TTS backend ✅ shipped (PR #8)

**Upstream (verified).** [0xShug0/audio.cpp](https://github.com/0xShug0/audio.cpp)
— ggml-based C++ audio inference engine (TTS/STT/VAD/voice conversion),
CPU/CUDA/ROCm/Vulkan/Metal, Windows portable builds, model zoo on HF
(`audio-cpp/audio.cpp-gguf`); v0.9.3 includes an **XTTS v2 port with
emotion control**; supports zero-shot voice cloning via `--voice-ref` (our
`hailey_voice.wav` works unchanged); ships `audiocpp_server` exposing
**OpenAI-compatible `POST /v1/audio/speech`** (+transcriptions); C ABI;
community Python wrappers. No PyPI package named `audiocpp`.

**Design.** Two orthogonal settings:

- `TTS_MODE=service|embedded` — `service` keeps today's standalone :8104 flow;
  `embedded` runs synthesis inside the app process (default).
- `TTS_BACKEND=audiocpp|coqui` — default `audiocpp` for `embedded`;
  `coqui` is the v0.2 in-process backend (fallback / A-B).

Embedded audiocpp implementation: a managed **child process**
`audiocpp_server` (binary path via `AUDIOCPP_SERVER_PATH`, auto-download
helper `scripts/get_audiocpp.ps1/.sh` for portable builds) on a private port;
synthesis = one `httpx` POST `/v1/audio/speech`
(`model=xtts`, `voice_ref=<VOICE_SAMPLE_PATH>`, response format wav).
Process supervision (restart-on-crash, clean shutdown in lifespan) lives in
`companion/audiocpp.py`.

**Benchmark (acceptance #3).** `scripts/tts_bench.py`: synthesizes the same
5 texts per backend, reports RTF (synth_seconds / audio_seconds) and
time-to-first-audio into `docs/TTS_BENCHMARK.md` (filled from a GPU-box run;
CI only smoke-tests the script's parsing).

**Compatibility (acceptance #2).** When `TTS_MODE=service`, orchestrator keeps
calling `TTS_URL` exactly as today; `TTS_BACKEND=coqui` preserves current
quality parity.

**Tests:** backend selection logic, server-process lifecycle (fake binary),
payload construction, WAV passthrough.

**Files:** `companion/audiocpp.py`, `services/tts/service.py` (backend
registry), `services/orchestrator/service.py` (embedded path),
`scripts/get_audiocpp.*`, `scripts/tts_bench.py`, `docs/TTS_BENCHMARK.md`,
config, `.env.example`, README.

**Risks:** Windows build availability (portable Vulkan builds published; pin
a release in docs, vendor script validates checksum); model download size
(cached like GGUFs); voice cloning quality parity vs Coqui (A-B benchmark
before flipping the default).

---

## Issue #3 — Tool-using harness with approval and auto modes ✅ shipped (PR #10)

**Design.** Tool calling via the OpenAI-compatible `tools` API.

- `companion/tools/` — registry of machine tools: `fs.read/fs.write/fs.list`
  (sandboxed to `TOOL_FS_ROOTS` allowlist), `app.launch`
  (`TOOL_APP_ALLOWLIST`), `system.info`, `web.search` (opt-in). Each tool =
  name, JSON schema, handler, risk level, `enabled` flag.
- `services/llm` gains `POST /chat/tools` (messages + tool specs → tool_calls
  | text reply, keeps history).
- `services/orchestrator` runs the **agentic loop**: send tools, execute
  tool_calls, feed results back, until text reply. **Speech policy (AC2):**
  only the final conversational text goes to TTS; tool calls/results are
  console-only.
- **Modes (`HARNESS_MODE=approval|auto`)**
  - `approval`: plan summary → TTS + console diff → spoken yes/no via a new
    `POST /listen` on the wake-word service (recording, STT, keyword match,
    timeout=deny) → execute only on yes. (AC3)
  - `auto`: spoken plan acknowledgment, execute immediately, no per-action
    prompts; speaks a question only when blocked/needs input; announces
    completion. (AC4, AC5)
- Permission boundary: allowlists + risk levels; a tool above
  `TOOL_MAX_RISK=low|medium|high` forces approval even in auto mode.

**Tests:** registry/schema validation, loop mechanics (fake tool LLM),
approval gating (deny path, timeout), speech-policy unit tests (tool payloads
never reach TTS).

**Files:** `companion/tools/*`, `services/llm/service.py`,
`services/orchestrator/service.py`, `services/wake_word/service.py`
(`/listen`), config, `.env.example`, README.

**Risks:** small local models produce weak tool calls (docs: recommend a
tool-calling model, e.g. qwen2.5 family); spoken yes/no reliability (typed
`y/n` console fallback); destructive file ops (allowlist + approval floor).

---

## Issue #4 — Optional customizable harness activity animation ✅ shipped (PR #9)

**Design.** `companion/activity.py`: dependency-free ANSI terminal animator
(thread, TTY-gated, `stop()` idempotent) with a style registry:

- `spinner` (2D braille), `pixels` (block-art equalizer),
  `orb` (truecolor particle orb), `net` (neural-net graph glyph pulse);
  `off` disables.
- State model: `idle / listening / thinking / speaking / tool:<name>` —
  drives glyph/color/intensity. Orchestrator + wake-word consoles update state
  at pipeline transitions (in-process module, no network).

**Settings:** `ACTIVITY_ANIMATION=off|spinner|pixels|orb|net`,
`ACTIVITY_FPS`, `ACTIVITY_COLOR`, `ACTIVITY_WIDTH`; all disableable via env
flags (AC1). Styles + preferences documented (AC2). Renders on a dedicated
screen region and restores the console on exit — never interleaves with logs
mid-line (AC3).

**Tests:** style registry, frame generation (pure functions), state
transitions, env parsing.

**Files:** `companion/activity.py`, service hooks (orchestrator, wake_word),
config, `.env.example`, README.

**Risks:** Windows console ANSI (Windows Terminal is default on 11; legacy
conhost gets plain spinner fallback); `rich`/`blessed` deliberately avoided to
keep zero new dependencies.

---

## Issue #5 — Integrate ICM architecture + portable shared knowledge directory ✅ shipped (PR #11)

**Upstream (verified).** [RinDig/icm-architect](https://github.com/RinDig/icm-architect)
— MIT-licensed agent skill implementing **ICM (Interpretable Context
Methodology)**, "folder structure as agent architecture" (paper:
arXiv 2603.16021). Standard Agent Skills format (`SKILL.md`), portable across
Codex/Claude/Copilot/Cursor; primitives: sequence / shelf / catalog; forms:
pipeline, record library, **knowledge bundle**, context map, system map; entry
file `AGENTS.md`; stdlib-Python `scripts/` (link check, graph render, index
generation). Active (pushed Oct 2026), 11.6k stars, 1k forks. Maintenance and
licensing: healthy, MIT → suitable.

**Design.**

- **Vendor the skill:** `skills/icm-architect/` (pinned release, `VENDORED.md`
  provenance: source URL, commit, date, license). Companion's own repo layout
  gets an ICM pass (restructure mode) as the dogfood.
- **Portable knowledge directory:** `KNOWLEDGE_DIR` (default `./knowledge`),
  an ICM *knowledge-bundle* workspace: `AGENTS.md` entry file → catalog files
  → shelves of markdown notes with front-matter (title, tags, updated,
  source). Documented in `docs/KNOWLEDGE_DIR.md`; format is plain
  folders+markdown, no Companion-specific runtime → any harness/model can use
  it (AC2).
- **First-class harness tool (AC3, AC4):** `knowledge.search` /
  `knowledge.read` / `knowledge.list` tools in the #3 registry — the
  orchestrator injects a compact catalog index into context (via the #1
  templates mechanism) and the model calls the tools to drill down. A
  `python -m companion.knowledge index|validate` CLI maintains indexes using
  the skill's stdlib scripts.

**Tests:** discovery (walk AGENTS.md + catalogs), index build, search
ranking, path-safety (no reads outside the dir), skill file integrity.

**Files:** `skills/icm-architect/`, `knowledge/` seed workspace,
`companion/knowledge.py`, `companion/tools/` additions,
`docs/KNOWLEDGE_DIR.md`, `docs/ICM.md`, config, `.env.example`, README.

**Risks:** "authorized harnesses" scoping (v1 = filesystem permissions;
future: signed manifests); upstream changes (vendored pin + provenance,
update script).

---

## Sequencing summary

Ship #1 → #2 → #4 → #3 → #5. Each landed as a PR on top of the v0.2 foundation
with CI green. #3 and #5 are the two largest; both reuse infrastructure shipped
by the first three. **This sequence is complete** — see the Shipped status
table at the top.
