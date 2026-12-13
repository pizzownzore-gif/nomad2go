#!/usr/bin/env bash
# Install the offline FDA Drug Reference (openFDA labels -> SQLite).
# DRUG_SCOPE=otc (default) keeps over-the-counter labels only;
# DRUG_SCOPE=all keeps prescription labels too.
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}" "${POCKET_HOME:?}"
mkdir -p "$APP_DIR" "$DATA_DIR"
cp -a "$POCKET_HOME/services/drugref/." "$APP_DIR/"
echo "==> Downloading FDA drug labels from openFDA (about 1.9 GB total,"
echo "    resumable — already-downloaded parts are kept)..."
python3 "$APP_DIR/ingest.py" "$DATA_DIR" "${DRUG_SCOPE:-otc}"
echo "==> Drug Reference installed."
