#!/usr/bin/env bash
# Install Survival Guides: preloaded HTML quick guides ship with the
# backend, so there is nothing to download. This just sets up dirs
# and copies the service in. The optional full PDF manuals pack
# (~55 MB) is downloaded from inside the card, on demand.
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}" "${POCKET_HOME:?}"
mkdir -p "$APP_DIR" "$DATA_DIR/manuals"
cp -a "$POCKET_HOME/services/guides/." "$APP_DIR/"
rm -rf "$APP_DIR/__pycache__"
echo "==> Survival Guides ready: 15 preloaded quick guides, no download."
echo "    Optional full PDF manuals can be downloaded inside the card."
