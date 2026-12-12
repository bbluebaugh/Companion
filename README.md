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
| `tts`            | 8104 | Coqui XTTS-v2 voice cloning from your reference WAV               |
| `orchestrator`   | 8100 | Runs STT → LLM → TTS per utterance and owns speaker playback      |

## Prerequisites

- **Python 3.10 – 3.11** (required by Coqui TTS / XTTS-v2).
- A **microphone** and **speakers/headphones**.
- An **OpenAI-compatible LLM server**. The easiest is
  [Ollama](https://ollama.com): `ollama pull mistral-nemo:12b`.
- A **GPU is strongly recommended** for XTTS-v2. CPU-only works but synthesis
  is slow.
- Your voice + wake-word assets (already in this repo, see below):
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
services/tts/             XTTS-v2 voice cloning
services/orchestrator/    pipeline glue + speakers
scripts/                  run_all.ps1 / run_all.sh launchers
voice_samples/            XTTS speaker-reference WAV (gitignored)
openwakeword_custom/      custom wake-word models (gitignored)
voice_assistant.py        legacy v0.1 monolith, kept for reference
```

## Troubleshooting

- **`TTS` install fails** → you are on Python 3.12+; create a 3.10/3.11 env.
- **No wake-word triggers** → verify `WAKE_WORD_MODEL_PATH` and
  `WAKE_WORD_LABEL` (check the service log for the loaded label), lower
  `WAKE_WORD_THRESHOLD` slightly, confirm the mic with `GET :8101/health`.
- **`Voice sample not found`** from TTS → set `VOICE_SAMPLE_PATH` to an
  existing WAV (3–10 s, clean, mono is fine).
- **Slow answers** → LLM time dominates: use a smaller model / GPU. TTS on CPU
  is slow; prefer CUDA (`TTS_DEVICE=auto` picks it).
- **Google STT is cloud** → for fully local, `pip install faster-whisper` and
  set `STT_ENGINE=whisper`.
- **Model server not running** → the companion says so out loud; start Ollama
  (or your server) and check `GET :8103/health`.

## Legacy

[`voice_assistant.py`](voice_assistant.py) is the original single-file v0.1
implementation (mic → wake word → STT → Ollama → XTTS in one process). It is
kept untouched as a reference; the services in `services/` replace it.
