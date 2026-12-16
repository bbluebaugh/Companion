# Regenerating the personal assets

Companion ships without the original personal files (the voice clip and the
custom wake-word model are per-voice and were not committed to git). This
guide gets you working replacements in about 15 minutes.

## 1. Voice sample — `voice_samples/hailey_voice.wav`

XTTS-v2 clones a voice from a short clean reference clip. Any intelligible
recording works; quality of the clip = quality of the voice.

1. Record **3–10 seconds** of the target voice reading anything (the voice
   samples on the [Coqui XTTS-v2 model card](https://huggingface.co/coqui/XTTS-v2)
   are 6–10 s). Quiet room, no music, no reverb, phone voice memo is fine.
2. Convert to a plain WAV if needed (mono, 22.05/24/44.1 kHz all work — XTTS
   resamples internally):
   ```powershell
   # with ffmpeg
   ffmpeg -i memo.m4a -ac 1 -ar 22050 voice_samples/hailey_voice.wav
   ```
3. That's it: `VOICE_SAMPLE_PATH` already points at
   `voice_samples/hailey_voice.wav`. The TTS service warns at startup when the
   file is missing; `/health` shows `voice_sample_found`.

Keep it in the 6–30 s range: under ~3 s cloning gets unstable, over ~30 s
just slows synthesis. The audio.cpp backend (issue #2) uses the same clip
(`--voice-ref` equivalent).

## 2. Wake word — `openwakeword_custom/leer-uh.onnx`

Retrain the "leer-uh" wake word (or pick your own phrase) with openWakeWord's
official training notebook — no local GPU needed:

> **Model architecture check.** The runtime needs an openwakeword **v0.2.x**
> model (ONNX input `melspect_spec`, shape (1, 8, 32, 16)). v0.1-era models
> expect a (1, 204, 40) input and crash at runtime with
> `INVALID_ARGUMENT ... Expected: 204`. The notebook below produces v0.2.x
> models; a `.onnx` backed up from the v0.1 days must be retrained.

1. Open the Colab notebook:
   <https://github.com/dscripka/openWakeWord#training-new-models> →
   "Training Notebooks" → *training_new_models_example.ipynb*.
2. Set the wake-word text to `"leer uh"` (say it naturally: the target phrase
   is transcribed phonetically; the original model's stem "leer-uh" is just
   its name).
3. Run the notebook; it synthesizes positive samples, generates negatives
   from PLSA, and trains an ONNX model (~1 h on the free Colab runtime).
4. Download the resulting `.onnx` and save it as
   `openwakeword_custom/leer-uh.onnx` (names must match
   `WAKE_WORD_MODEL_PATH` / `WAKE_WORD_LABEL` in `.env`).
5. Tune sensitivity: start at `WAKE_WORD_THRESHOLD=0.5`; raise it if it
   triggers on random speech, lower it if it misses.

Want a stock word instead? Pretrained models
(<https://github.com/dscripka/openWakeWord#pre-trained-models>, e.g.
`hey_jarvis`) need no training — download the `.onnx`, point
`WAKE_WORD_MODEL_PATH` at it, and set `WAKE_WORD_LABEL` to the model's name
(e.g. `hey_jarvis`).

## 3. `.env`

`.env` is gitignored and personal. Recreate it any time:

```powershell
copy .env.example .env   # Windows
cp .env.example .env     # Linux
```

Then set at least `VOICE_SAMPLE_PATH`, `WAKE_WORD_MODEL_PATH`,
`WAKE_WORD_LABEL`, and your LLM endpoint. Every setting and its default is
documented in `.env.example`.
