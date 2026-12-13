#!/usr/bin/env bash
# Download prebuilt audio.cpp binaries (issue #2 TTS backend).
#
# Usage:  ./scripts/get_audiocpp.sh [VERSION] [ASSET] [DEST]
#   VERSION default: v0.9.8
#   ASSET   default: ubuntu-x64-vulkan-portable   (macOS: macos-arm64-metal)
#   DEST    default: ./audio_cpp
set -euo pipefail

VERSION="${1:-v0.9.8}"
ASSET="${2:-ubuntu-x64-vulkan-portable}"
DEST="${3:-./audio_cpp}"

# macOS users: ASSET=macos-arm64-metal (archive is .tar.gz)
case "$ASSET" in
  macos-*|ubuntu-*) EXT=tar.gz ;;
  *) EXT=zip ;;
esac
NAME="audio-${VERSION}-bin-${ASSET}"
URL="https://github.com/0xShug0/audio.cpp/releases/download/${VERSION}/${NAME}.${EXT}"

mkdir -p "$DEST"
echo "Downloading $URL"
curl -L --fail -o "$DEST/$NAME.$EXT" "$URL"

case "$EXT" in
  tar.gz) tar -xzf "$DEST/$NAME.$EXT" -C "$DEST" ;;
  zip) unzip -o "$DEST/$NAME.$EXT" -d "$DEST" ;;
esac
rm -f "$DEST/$NAME.$EXT"

cat <<EOF

Done. Next steps:
  1. Download XTTS v2 GGUF weights (CPML license, accept on Hugging Face):
       https://huggingface.co/onicubag/xTTSv2-GGUF
     Put a Q8_0 package (one GPT gguf + xtts-v2-vocoder-f16.gguf) in
       $DEST/models/XTTS-v2-Q8
  2. Copy scripts/audiocpp_server.example.json next to the binaries and
     adjust 'path' / 'backend' if needed.
  3. Start the server:
       ./audiocpp_server --config audiocpp_server.json
     Check http://127.0.0.1:8080/health
  4. Set in .env:  TTS_ENGINE=audiocpp
     Then run scripts/tts_bench.py to benchmark against the Coqui backend.
EOF
