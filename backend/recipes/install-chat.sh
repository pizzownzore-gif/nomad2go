#!/usr/bin/env bash
# Install the AI Chat front end (static page talking to Ollama's API).
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}" "${POCKET_HOME:?}"
mkdir -p "$APP_DIR" "$DATA_DIR"
cp -a "$POCKET_HOME/services/chat/." "$APP_DIR/"
echo "==> AI Chat installed. It talks to Ollama at 127.0.0.1:11434;"
echo "    make sure Ollama is started and a model is downloaded."
