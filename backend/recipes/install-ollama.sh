#!/usr/bin/env bash
# Install Ollama (arm64 Linux build) inside proot Debian.
#
# Do NOT use the official install.sh here: it detects architecture with
# uname -m, and proot reports x86_64 even on arm64 phones, so it
# downloads the amd64 bundle and the binary won't run. Download the
# arm64 package directly instead (official manual-install route).
# No systemd service or user creation — the dashboard runs `ollama serve`.
set -e

: "${APP_DIR:?APP_DIR not set}"
: "${DATA_DIR:?DATA_DIR not set}"
mkdir -p "$APP_DIR" "$DATA_DIR/models"

URL="https://ollama.com/download/ollama-linux-arm64.tar.zst"
TARBALL="/tmp/ollama-linux-arm64.tar.zst"

if ! command -v zstd >/dev/null 2>&1; then
  echo "==> Installing zstd (needed to unpack Ollama)..."
  apt-get update -qq && apt-get install -y -qq zstd
fi

echo "==> Downloading Ollama arm64 build..."
if ! curl -fL --progress-bar -o "$TARBALL" "$URL"; then
  echo "ERROR: Ollama download failed from $URL" >&2
  echo "Check your internet connection and try installing again." >&2
  exit 1
fi

echo "==> Installing to /usr (bin/ollama + lib/ollama)..."
rm -rf /usr/lib/ollama
if ! tar --zstd -xf "$TARBALL" -C /usr; then
  echo "ERROR: could not unpack Ollama package." >&2
  exit 1
fi
rm -f "$TARBALL"

echo "==> Verifying..."
if ! ollama --version; then
  echo "ERROR: ollama binary installed but does not run on this device." >&2
  exit 1
fi

echo "==> Ollama install complete."
echo "    Models will live in $DATA_DIR/models"
echo "    Start Ollama from the dashboard, then download a model"
echo "    from its card."
