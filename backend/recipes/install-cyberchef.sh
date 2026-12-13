#!/usr/bin/env bash
# Install CyberChef (static web app) from the latest GitHub release.
#
# Verified 2026-12-12: latest release v11.7.0, asset named
# CyberChef_<commit-sha>.zip (older releases used CyberChef_vX.Y.Z.zip).
# Inside the zip the app entry point is CyberChef_vX.Y.Z.html; we copy
# it to index.html so a plain static server serves it at /.
set -e

: "${APP_DIR:?APP_DIR not set}"
: "${DATA_DIR:?DATA_DIR not set}"
mkdir -p "$APP_DIR" "$DATA_DIR"

echo "==> Finding latest CyberChef release..."
zip_url="$(curl -fsSL https://api.github.com/repos/gchq/CyberChef/releases/latest \
  | grep -oE '"browser_download_url": *"[^"]*CyberChef_[^"]*\.zip"' \
  | head -n 1 \
  | sed -E 's/.*"(https:[^"]+)"/\1/')"
if [ -z "$zip_url" ]; then
  echo "ERROR: could not find a CyberChef_*.zip asset in the latest release" >&2
  exit 1
fi
echo "    $zip_url"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "==> Downloading (about 80 MB)..."
wget -q --show-progress -O "$TMP/cyberchef.zip" "$zip_url"

echo "==> Unzipping into $APP_DIR..."
unzip -q -o "$TMP/cyberchef.zip" -d "$APP_DIR"

main_html="$(find "$APP_DIR" -maxdepth 2 -name 'CyberChef_*.html' | head -n 1)"
if [ -z "$main_html" ]; then
  echo "ERROR: CyberChef_*.html not found after unzip" >&2
  exit 1
fi
cp "$main_html" "$APP_DIR/index.html"
echo "    entry point: $(basename "$main_html") -> index.html"

echo "==> CyberChef install complete."
