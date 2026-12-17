"""Benchmark Companion TTS backends (issue #2).

Times synthesis of fixed texts against one or both backends and writes a
markdown report (default ``docs/TTS_BENCHMARK.md``):

* Coqui XTTS-v2 via the Companion TTS service:  ``--tts-url http://localhost:8104``
* audio.cpp server directly:                     ``--audiocpp-url http://127.0.0.1:8080``

Run from the repository root with the services/servers up, e.g.:

    python scripts/tts_bench.py --runs 5

Each target is warmed up once (excluded), then timed per run. Audio duration
is measured from the returned WAV, so real-time factor (RTF < 1 = faster than
realtime) is comparable across backends.
"""
from __future__ import annotations

import argparse
import io
import statistics
import sys
import time
import wave
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from companion.audiocpp import build_speech_request  # noqa: E402

TEXTS = {
    "short": "Hey, that's a great question.",
    "medium": (
        "I checked the weather for tomorrow: mostly sunny in the morning, "
        "with a few clouds rolling in by late afternoon."
    ),
    "long": (
        "So here is the plan. In the morning we finish the kitchen shelf, "
        "then we take the boxes to the garage after lunch. If it starts to "
        "rain we stop, make coffee, and pick it up again in the evening. "
        "I already put the screws and the brackets on the workbench."
    ),
}


def wav_duration_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _client(timeout: float) -> httpx.Client:
    """Direct connection. Bench targets are local services; trust_env=False
    ignores HTTP(S)_PROXY/ALL_PROXY, whose TLS interception of localhost
    traffic causes SSL WRONG_VERSION_NUMBER failures in proxied shells."""
    return httpx.Client(timeout=timeout, trust_env=False)


def bench(url: str, text: str, timeout: float, *, target: str, model: str, voice_ref: str) -> tuple[float, float]:
    t0 = time.perf_counter()
    with _client(timeout) as client:
        if target == "tts":
            resp = client.post(f"{url.rstrip('/')}/synthesize", json={"text": text})
        else:
            payload = build_speech_request(text, model_id=model, voice_ref=voice_ref or None)
            resp = client.post(f"{url.rstrip('/')}/v1/audio/speech", json=payload)
    elapsed = time.perf_counter() - t0
    resp.raise_for_status()
    return elapsed, wav_duration_seconds(resp.content)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tts-url", default="", help="Companion TTS service, e.g. http://localhost:8104")
    ap.add_argument("--audiocpp-url", default="", help="audio.cpp server root, e.g. http://127.0.0.1:8080")
    ap.add_argument("--model", default="xtts", help="audio.cpp model id (with --audiocpp-url)")
    ap.add_argument("--voice-ref", default="", help="reference WAV path for audio.cpp")
    ap.add_argument("--runs", type=int, default=3, help="timed runs per text (plus one warmup)")
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--out", default="docs/TTS_BENCHMARK.md")
    args = ap.parse_args()

    if not (args.tts_url or args.audiocpp_url):
        ap.error("give at least one of --tts-url / --audiocpp-url")

    targets = []
    if args.tts_url:
        meta = {}
        try:
            with _client(10.0) as client:
                meta = client.get(f"{args.tts_url.rstrip('/')}/health").json()
        except httpx.HTTPError:
            pass
        targets.append(("tts", args.tts_url, f"Companion TTS ({meta.get('engine', '?')})"))
    if args.audiocpp_url:
        targets.append(("audiocpp", args.audiocpp_url, f"audio.cpp (model {args.model})"))

    rows: list[dict] = []
    failures = 0
    for label, url, target in targets:
        for text_name, text in TEXTS.items():
            try:
                bench(url, text, args.timeout, target=label, model=args.model, voice_ref=args.voice_ref)
                samples = []
                for _ in range(args.runs):
                    elapsed, audio = bench(
                        url, text, args.timeout, target=label, model=args.model, voice_ref=args.voice_ref
                    )
                    samples.append((elapsed, audio))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"FAIL {target} / {text_name}: {exc}", file=sys.stderr)
                if "SSL" in str(exc).upper():
                    print(
                        "  hint: an SSL error against a plain-HTTP local service "
                        "usually means a proxy is intercepting localhost. This "
                        "script already bypasses env proxies (trust_env=False); "
                        "check for a system/interception proxy (Fiddler, Charles, "
                        "mitmproxy) on the machine.",
                        file=sys.stderr,
                    )
                rows.append({"target": target, "text": text_name, "error": str(exc)})
                continue
            mean = statistics.mean(s[0] for s in samples)
            med = statistics.median(s[0] for s in samples)
            audio = samples[0][1]
            rows.append(
                {
                    "target": target,
                    "text": text_name,
                    "chars": len(text),
                    "audio_s": round(audio, 2),
                    "mean_s": round(mean, 2),
                    "median_s": round(med, 2),
                    "rtf": round(mean / audio, 3) if audio else None,
                }
            )
            print(f"{target} / {text_name}: mean {mean:.2f}s, audio {audio:.2f}s, RTF {mean / audio:.3f}")

    lines = [
        "# TTS backend benchmark",
        "",
        f"Generated by `scripts/tts_bench.py` on {datetime.now(timezone.utc).isoformat(timespec='seconds')}.",
        f"Runs per text: {args.runs} (one warmup excluded). RTF < 1 = faster than realtime.",
        "",
        "| backend | text | chars | audio (s) | mean synth (s) | median (s) | RTF |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        if "error" in r:
            lines.append(f"| {r['target']} | {r['text']} | - | - | - | - | FAILED: {r['error']} |")
        else:
            lines.append(
                f"| {r['target']} | {r['text']} | {r['chars']} | {r['audio_s']} "
                f"| {r['mean_s']} | {r['median_s']} | {r['rtf']} |"
            )
    lines.append("")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {out}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
