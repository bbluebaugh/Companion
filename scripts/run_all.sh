#!/usr/bin/env bash
# Start every Companion service. Ctrl+C stops them all.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

pids=()
cleanup() {
    echo "Stopping Companion services..."
    for pid in "${pids[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
}
trap cleanup EXIT INT TERM

start() {
    echo "Starting $1 ..."
    python -m "$2" &
    pids+=($!)
    sleep 2  # stagger so ports settle before dependent services start
}

# Model services first (TTS downloads/loads XTTS-v2 on first run — slow).
start stt          services.stt.service
start llm          services.llm.service
start tts          services.tts.service
start orchestrator services.orchestrator.service
# Wake word last: it grabs the microphone immediately.
start wake-word    services.wake_word.service

echo
echo "All services started. The TTS service loads XTTS-v2 and can take a while"
echo "(first run downloads the model). Watch its log for 'TTS model loaded'"
echo "before saying the wake word. Ctrl+C stops everything."
wait
