#!/usr/bin/env bash
# Install Ollama (arm64 Linux build) inside proot Debian.
# The official install script is known to work in proot; its systemd
# service step cannot work there, so we tolerate a non-zero exit from
# the script and verify the binary ourselves instead.
set -e

: "${APP_DIR:?APP_DIR not set}"
: "${DATA_DIR:?DATA_DIR not set}"
mkdir -p "$APP_DIR" "$DATA_DIR/models"

echo "==> Installing Ollama..."
curl -fsSL https://ollama.com/install.sh | sh || \
  echo "    (install script reported an issue — usually the systemd step, which proot cannot do; verifying binary next)"

echo "==> Verifying..."
ollama --version

echo "==> Ollama install complete."
echo "    Models will live in $DATA_DIR/models"
echo "    Pull your first model from inside Debian:"
echo "      OLLAMA_MODELS=$DATA_DIR/models ollama pull llama3.2:3b"
echo "    (Ollama must be running — start it from the dashboard first.)"
