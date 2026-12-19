#!/usr/bin/env bash
# Install Local Chat: the chat server ships with the backend, so
# there is nothing to download. This just sets up dirs and copies
# the service in. Chat history lives in DATA_DIR and is kept.
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}" "${POCKET_HOME:?}"
mkdir -p "$APP_DIR" "$DATA_DIR"
cp -a "$POCKET_HOME/services/chat/." "$APP_DIR/"
rm -rf "$APP_DIR/__pycache__"
echo "==> Local Chat ready: LAN-only chat hosted on this phone, no download."
echo "    Start in shared mode so others on your network can join."
