#!/usr/bin/env bash
# Install offline maps: MapLibre viewer + a Protomaps PMTiles extract
# for the region chosen in the dashboard picker (MAP_BBOX/MAP_MAXZOOM).
set -e
: "${APP_DIR:?}" "${DATA_DIR:?}" "${POCKET_HOME:?}"
mkdir -p "$APP_DIR" "$DATA_DIR"
MAP_BBOX="${MAP_BBOX:--85.61,30.36,-80.84,35.00}"
MAP_MAXZOOM="${MAP_MAXZOOM:-15}"

cp -a "$POCKET_HOME/services/maps/." "$APP_DIR/"

echo "==> Downloading map viewer libraries..."
wget -q -O "$APP_DIR/maplibre-gl.js"  https://unpkg.com/maplibre-gl@4/dist/maplibre-gl.js
wget -q -O "$APP_DIR/maplibre-gl.css" https://unpkg.com/maplibre-gl@4/dist/maplibre-gl.css
wget -q -O "$APP_DIR/pmtiles.js"      https://unpkg.com/pmtiles@3/dist/pmtiles.js

echo "==> Downloading label fonts..."
mkdir -p "$APP_DIR/fonts/Noto Sans Regular"
for range in 0-255 256-511 512-767 768-1023 1024-1279 8192-8447; do
  wget -q -O "$APP_DIR/fonts/Noto Sans Regular/$range.pbf" \
    "https://protomaps.github.io/basemaps-assets/fonts/Noto%20Sans%20Regular/$range.pbf" || true
done

echo "==> Downloading pmtiles tool..."
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
API_JSON="$(wget -qO- https://api.github.com/repos/protomaps/go-pmtiles/releases/latest)"
PMTILES_URL="$(echo "$API_JSON" | grep -oE 'https://[^"]+Linux_arm64\.tar\.gz' | head -n 1)"
wget -q -O "$TMP/pmtiles.tar.gz" "$PMTILES_URL"
tar -xzf "$TMP/pmtiles.tar.gz" -C "$TMP"
PMTILES_BIN="$(find "$TMP" -name pmtiles -type f | head -n 1)"
chmod +x "$PMTILES_BIN"

echo "==> Finding latest Protomaps planet build..."
BUILD_KEY="$(wget -qO- https://build-metadata.protomaps.dev/builds.json \
  | grep -oE '"key":"[0-9]+\.pmtiles"' | tail -n 1 | grep -oE '[0-9]+\.pmtiles')"
echo "    build: $BUILD_KEY"

echo "==> Extracting your region (bbox $MAP_BBOX, max zoom $MAP_MAXZOOM)..."
echo "    This downloads only your region's tiles — can take a while."
"$PMTILES_BIN" extract "https://build.protomaps.com/$BUILD_KEY" \
  "$DATA_DIR/map.pmtiles" --bbox="$MAP_BBOX" --maxzoom="$MAP_MAXZOOM"

echo "==> Offline map ready: $(du -h "$DATA_DIR/map.pmtiles" | cut -f1)"

echo "==> Installing offline routing engine (Valhalla)..."
# Debian has no valhalla package; pyvalhalla ships an aarch64 wheel
# with the engine + binaries. Venv under APP_DIR; maps server.py
# picks it up from there. Failure is non-fatal: maps still work and
# the Routing panel retries engine setup on first pack download.
if python3 -m venv "$APP_DIR/.venv" 2>/dev/null; then
  "$APP_DIR/.venv/bin/pip" install --quiet pyvalhalla==3.9.3 \
    && echo "    routing engine ready" \
    || echo "    routing engine install failed — Routing panel will retry"
else
  echo "    python3-venv unavailable — Routing panel will set up the engine later"
fi
