# Companion
LLM based companion app utilizing open source utilities to run entirely locally for personal use.
This project is designed to use OpenAI API compatible endpoints so that you can use whichever VLM server you wish.

Say the wake word, speak your request, and the companion answers out loud in a
cloned voice — all on your own hardware.

## How it works

```
                        +------------------+
  microphone  +-------> |  wake-word       |  openWakeWord listens for your
                        |  service :8101   | wake word, then records the phrase
                        +--------+---------+
                                 |  POST /v1/utterance (WAV)
                                 v
                        +------------------+
                        |  orchestrator    |  owns the speakers, runs:
                        |  service :8100   | STT -> LLM -> TTS -> playback
                        +--+-----+------+--+
                           |     |      |
                           v     v      v
                   +---------+ +--------+ +----------+
                   |   STT    | |  LLM   | |   TTS    |
                   |  :8102   | | :8103  | |  :8104   |
                   +----------+ +--------+ +----------+
                                        |
                                        v
                          any OpenAI-compatible endpoint
                     (Ollama, LM Studio, llama.cpp, vLLM, ...)
```

Each box is an independent FastAPI service; they talk over local HTTP with raw
WAV/JSON payloads.

| Service          | Port | Responsibility                                                   |
| ---------------- | ---- | ---------------------------------------------------------------- |
| `wake_word`      | 8101 | Owns the microphone; openWakeWord detection + phrase recording    |
| `stt`            | 8102 | Speech-to-text (Google Web Speech, or local `faster-whisper`)     |
| `llm`            | 8103 | Chat via any OpenAI-compatible endpoint; keeps rolling history    |
| `tts`            | 8104 | Voice cloning — Coqui XTTS-v2 (default) or an audio.cpp server    |
| `orchestrator`   | 8100 | Runs STT → LLM → TTS per utterance and owns speaker playback      |

## Prerequisites

- **Python 3.10 – 3.11** (required by Coqui TTS / XTTS-v2).
- A **microphone** and **speakers/headphones**.
- An **OpenAI-compatible LLM server**. The easiest is
  [Ollama](https://ollama.com): `ollama pull mistral-nemo:12b`.
- A **GPU is strongly recommended** for XTTS-v2. CPU-only works but synthesis
  is slow.
- Your voice + wake-word assets (personal files, not in git — see
  [`docs/ASSET_SETUP.md`](docs/ASSET_SETUP.md) to (re)create them in ~15 min):
  - `voice_samples/hailey_voice.wav` — a 3–10 s clean clip of the voice to clone.
  - `openwakeword_custom/leer-uh.onnx` — your custom openWakeWord model
    (train one with the [openWakeWord training tools](https://github.com/dscripka/openWakeWord)).

## Installation

```bash
# from the repository root
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux:    source .venv/bin/activate
pip install -r requirements.txt
```

Notes:
- `pyaudio` / `simpleaudio` compile C extensions; on Windows use the prebuilt
  wheels for your Python version, on Linux install `portaudio19-dev` first.
- For **fully local speech-to-text**, also install the optional engine:
  `pip install faster-whisper` and set `STT_ENGINE=whisper`.

## Configuration

```bash
# Windows:  copy .env.example .env
# Linux:    cp .env.example .env
```

`.env` lives at the repository root and is gitignored. Every variable and its
default is documented in [`.env.example`](.env.example). The ones you are most
likely to change:

| Variable                        | Meaning                                             |
| ------------------------------- | --------------------------------------------------- |
| `LLM_BASE_URL`                  | Your OpenAI-compatible server (default Ollama `/v1`) |
| `LLM_MODEL`                     | Model name as the server knows it                    |
| `LLM_SYSTEM_PROMPT`             | The companion's personality                          |
| `VOICE_SAMPLE_PATH`             | Speaker-reference WAV for XTTS-v2 voice cloning      |
| `WAKE_WORD_MODEL_PATH`          | Your openWakeWord model file                         |
| `WAKE_WORD_LABEL`               | Prediction key of that model (e.g. `leer-uh`)        |
| `WAKE_WORD_THRESHOLD`           | Wake sensitivity (default `0.5`)                     |
| `STT_ENGINE`                    | `google` (default) or `whisper` (local)              |
| `TTS_ENGINE`                    | `coqui` (default) or `audiocpp` (see below)          |
| `ACTIVITY_ANIMATION`            | `off` / `spinner` / `pixels` / `orb` / `net`         |
| `HARNESS_MODE`                  | `chat` (default) / `approval` / `auto` (tool harness) |
| `KNOWLEDGE_DIR`                 | Portable knowledge bundle dir (default `./knowledge`; enables `knowledge.*` tools) |
| `CONTEXT_TEMPLATES`             | Templates from `companion/templates/` (e.g. `emotion_v1`) |
| `EMOTION_TAG_STYLE`             | `bracket` / `plain` / `off` emotion cue format       |

### Context templates & emotion tagging

A *template* is a markdown file in [`companion/templates/`](companion/templates)
injected as an extra system prompt after `LLM_SYSTEM_PROMPT`. Enable any of
them by name: `CONTEXT_TEMPLATES=emotion_v1` (comma-separated for several;
blank disables the mechanism).

The bundled **emotion_v1** template teaches the companion to convey one
emotion per reply. With `EMOTION_TAG_STYLE=bracket` the model prefixes
replies with a machine-readable tag like `[[emotion:happy]]`; the TTS service
strips it before speech (tags are never read aloud) and nudges punctuation
toward the emotion. XTTS-v2 has no native emotion API, so `plain` — emotion
through phrasing only — is often the best-sounding setting; run
`python scripts/emotion_eval.py` to build your own listening checklist
(written to `docs/EMOTION_EVAL.md`). The audio.cpp backend (issue #2) adds
true emotion control to compare against.

### audio.cpp TTS backend

[audio.cpp](https://github.com/0xShug0/audio.cpp) is a ggml-based audio
inference server (CUDA / Vulkan / CPU / Metal) with an OpenAI-compatible TTS
API and a community port of XTTS v2. Companion can use it as a drop-in TTS
backend — often much faster than the in-process Coqui stack, and it opens the
door to newer models (Qwen3-TTS, PocketTTS, Supertonic, ...):

```powershell
# 1. Get prebuilt binaries (defaults: latest release, portable Vulkan build)
.\scripts\get_audiocpp.ps1              # Windows
./scripts/get_audiocpp.sh               # Linux / macOS
# 2. Download XTTS v2 GGUF weights (CPML license) from
#    https://huggingface.co/onicubag/xTTSv2-GGUF  into  audio_cpp/models/XTTS-v2-Q8
# 3. Start the server with the example config
cd audio_cpp
audiocpp_server --config ..\scripts\audiocpp_server.example.json
# 4. Tell Companion to use it
echo TTS_ENGINE=audiocpp>> .env
```

The TTS service keeps cloning your voice with `VOICE_SAMPLE_PATH` (sent as
the audio.cpp voice-ref), so both engines share the same voice. Set
`AUDIOCPP_MODEL_ID` to the model `id` in your server config. Emotion: tags
are stripped before synthesis as usual; for **instruction-conditioned**
models set `AUDIOCPP_INSTRUCT_EMOTIONS=true` and the parsed `[[emotion:...]]`
name becomes an `instruct` directive (the XTTS v2 port ignores instruct, so
leave it off there). Benchmark both engines on your hardware:

```bash
python scripts/tts_bench.py --tts-url http://localhost:8104 --audiocpp-url http://127.0.0.1:8080
```

The report lands in [`docs/TTS_BENCHMARK.md`](docs/TTS_BENCHMARK.md).

### Activity animation

The wake-word and orchestrator consoles can show one animated line reflecting
what the harness is doing — `idle`, `listening`, `thinking`, `speaking` (and
`tool:<name>` once issue #3 lands). Pick a style, all pure-ANSI, zero new
dependencies:

| Style     | Look                                                    |
| --------- | ------------------------------------------------------- |
| `spinner` | 2D braille spinner (works everywhere, ASCII fallback)    |
| `pixels`  | Block-art equalizer whose energy tracks the state        |
| `orb`     | Truecolor particle orb (braille 2×2 cells, color pulses) |
| `net`     | Neural-net glyph graph with a traveling activation pulse |

```bash
ACTIVITY_ANIMATION=orb      # off | spinner | pixels | orb | net
ACTIVITY_COLOR=pink         # name, #ff88cc, or "255,136,204"
ACTIVITY_FPS=12             # 1..60
ACTIVITY_WIDTH=60           # 10..200
ACTIVITY_ANIMATION=off      # fully disabled (issue requirement: optional)
```

The animation paints a single dedicated line (save/restore-cursor), clears
itself before every log record, restores the console on exit, and stays
completely silent on non-interactive output (piped logs, CI) — it can never
interleave with log lines. `NO_COLOR=1` forces the plain ASCII variant;
legacy Windows consoles get the plain spinner automatically.

### Tool-using harness

Lyra can use machine tools by voice. Pick a mode:

| `HARNESS_MODE` | Behavior                                                            |
| -------------- | ------------------------------------------------------------------- |
| `chat`         | No tools — plain conversation (default, v0.2 behavior)              |
| `approval`     | Every tool call: spoken plan summary → spoken **yes/no** → execute only on yes |
| `auto`         | Spoken plan acknowledgment, execute immediately; asks only for tools above `TOOL_MAX_RISK`; announces completion |

Built-in tools: `fs.read` / `fs.list` (low risk, sandboxed to
`TOOL_FS_ROOTS`), `fs.write` (high risk, 64 KB cap), `system.info` (low),
`app.launch` (medium, allowlist `TOOL_APP_ALLOWLIST`), `web.search`
(`TOOL_WEB_SEARCH=true` to opt in). A tool more risky than
`TOOL_MAX_RISK` (default `medium`) **always** asks — even in `auto` mode.

```bash
HARNESS_MODE=auto
TOOL_FS_ROOTS=./workspace_tools,./notes   # create these dirs first
TOOL_APP_ALLOWLIST=notepad,code
TOOL_MAX_RISK=medium
```

- **Spoken approvals** ride on the wake-word service's new `POST /listen`:
  Lyra speaks the question through the same mic loop, transcribes your
  answer, and treats anything that isn't an unmistakable yes as a denial.
  If the mic is unavailable, the orchestrator falls back to typed `y/n` on
  its console.
- **Silent tools**: tool calls and results stay in the console log; only
  plan summaries, approval questions, and the final answer are spoken.
- Tool calling needs a tool-capable model — on Ollama, `qwen2.5:7b` (or
  the 14b) works well; small non-instruct models produce weak tool calls.

The activity animation (above) shows `tool:<name>` while a tool runs.

### Shared knowledge base

The repo ships a portable knowledge bundle in [`knowledge/`](knowledge)
(an ICM *knowledge bundle*: `AGENTS.md` → shelves → markdown notes — see
[`docs/KNOWLEDGE_DIR.md`](docs/KNOWLEDGE_DIR.md)). As soon as
`KNOWLEDGE_DIR` (default `./knowledge`) exists, three low-risk tools join
the harness: `knowledge.search`, `knowledge.read`, `knowledge.list`, and
the LLM tool chain receives a compact catalog of the notes. The directory
is plain markdown — share it on the network, edit it in any editor, point
any other agent harness at the same folder. The ICM architect skill is
vendored at [`skills/icm-architect/`](skills/icm-architect)
(assessment: [`docs/ICM.md`](docs/ICM.md)).

```powershell
python -m companion.knowledge index      # regenerate the catalog
python -m companion.knowledge validate   # frontmatter + link check
python -m companion.knowledge search "how do I set up"
```

## Usage

### Run everything at once

```powershell
# Windows (opens one window per service)
.\scripts\run_all.ps1
```

```bash
# Linux / macOS (Ctrl+C stops everything)
./scripts/run_all.sh
```

The launcher starts STT, LLM, TTS, and the orchestrator, then the wake-word
service. **The first TTS start downloads the XTTS-v2 weights and takes a
while** — wait for `TTS model loaded` in its window before talking.

Then:

1. Say your wake word (e.g. *"leer-uh"*).
2. The assistant beeps... no, it just listens — speak your request.
3. It transcribes, asks the LLM, and answers out loud in the cloned voice.

Check on the services any time:

```bash
curl http://127.0.0.1:8100/health   # aggregated health of all services
```

### Run services individually

Each service is a plain module — handy for development (restart only what you
changed). Always run from the repository root:

```bash
python -m services.wake_word.service     # :8101  (microphone)
python -m services.stt.service           # :8102
python -m services.llm.service           # :8103
python -m services.tts.service           # :8104  (slow to load)
python -m services.orchestrator.service  # :8100
```

Interactive API docs for every service: `http://127.0.0.1:<port>/docs`.

### Talk to the pipeline directly

You can skip the microphone entirely and send any WAV:

```bash
curl -X POST http://127.0.0.1:8100/v1/utterance \
  -H "Content-Type: audio/wav" --data-binary @hello.wav
# -> {"status":"ok","transcript":"...","reply":"...","played":true}
```

Individual pieces:

```bash
curl -X POST http://127.0.0.1:8102/transcribe   -H "Content-Type: audio/wav" --data-binary @hello.wav
curl -X POST http://127.0.0.1:8103/chat         -H "Content-Type: application/json" -d "{\"message\":\"hello\"}"
curl -X POST http://127.0.0.1:8104/synthesize   -H "Content-Type: application/json" -d "{\"text\":\"hello\"}" --output reply.wav
curl -X DELETE http://127.0.0.1:8103/history    # reset the conversation
```

### Running services on more than one machine

Hardware-heavy services can live on a GPU box: run TTS there (set
`TTS_HOST=0.0.0.0` on that machine) and point the client machine's `.env` at it
(`TTS_URL=http://gpu-box:8104`). Keep the wake-word and orchestrator services
on the machine with the microphone and speakers.

## Project layout

```
companion/                shared library (config, audio helpers)
services/wake_word/       microphone + openWakeWord
services/stt/             speech-to-text
services/llm/             OpenAI-compatible chat + history
services/tts/             TTS: Coqui XTTS-v2 (default) / audio.cpp client
services/orchestrator/    pipeline glue + speakers
scripts/                  run_all.ps1 / run_all.sh launchers
voice_samples/            XTTS speaker-reference WAV (gitignored; recreate via docs/ASSET_SETUP.md)
openwakeword_custom/      custom wake-word models (gitignored)
voice_assistant.py        legacy v0.1 monolith, kept for reference
```

## Troubleshooting

- **`TTS` install fails** → you are on Python 3.12+; create a 3.10/3.11 env.
- **No wake-word triggers** → verify `WAKE_WORD_MODEL_PATH` and
  `WAKE_WORD_LABEL` (check the service log for the loaded label), lower
  `WAKE_WORD_THRESHOLD` slightly, confirm the mic with `GET :8101/health`.
- **Wake-word `INVALID_ARGUMENT ... Expected: 204`** → the `.onnx` is an
  openwakeword **v0.1-era** model (input `(1, 204, 40)`), incompatible with
  the v0.2.x runtime. Retrain with the notebook in
  [`docs/ASSET_SETUP.md`](docs/ASSET_SETUP.md) §2 or download a pretrained
  v0.2 `.onnx`.
- **TTS: `register_pytree_node() got an unexpected keyword argument
  'flatten_with_keys_fn'`** → `transformers` is too new for Coqui XTTS-v2.
  Run `python -m pip install -r requirements.txt` (it pins
  `transformers==4.44.2`) or `python -m pip install "transformers==4.44.2"`.
- **`Voice sample not found`** from TTS → set `VOICE_SAMPLE_PATH` to an
  existing WAV (3–10 s, clean, mono is fine).
- **Slow answers** → LLM time dominates: use a smaller model / GPU. TTS on CPU
  is slow; prefer CUDA (`TTS_DEVICE=auto` picks it), or switch to the
  audio.cpp backend (`TTS_ENGINE=audiocpp`) and benchmark it.
- **`audio.cpp server unreachable`** from TTS → check
  `AUDIOCPP_BASE_URL`, confirm `GET http://127.0.0.1:8080/health` answers,
  and that `AUDIOCPP_MODEL_ID` matches a model `id` in the server config.
- **`SSL: WRONG_VERSION_NUMBER`** when a script calls a local service → an
  HTTP proxy (env var or interception proxy) is TLS-intercepting localhost
  traffic. The bench scripts bypass env proxies (`trust_env=False`); set
  `NO_PROXY=localhost,127.0.0.1` for other tools, or quit Fiddler/Charles/etc.
- **Google STT is cloud** → for fully local, `pip install faster-whisper` and
  set `STT_ENGINE=whisper`.
- **Model server not running** → the companion says so out loud; start Ollama
  (or your server) and check `GET :8103/health`.

## Legacy

[`voice_assistant.py`](voice_assistant.py) is the original single-file v0.1
implementation (mic → wake word → STT → Ollama → XTTS in one process). It is
kept untouched as a reference; the services in `services/` replace it.
